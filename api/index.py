"""WSGI entrypoint for Vercel preview deployments.

Vercel had nothing to run before this file existed. With no entrypoint and no
vercel.json, every push was built as a zero-config static project: the build
reported success because there was nothing to build, and the preview URL served
a repository with no index.html. This makes those previews run the real Django
app instead.

It is for previews only. Production is unchanged — the app ships as a container
image (see DEPLOY.md), and nothing here is imported by it.

The preview is deliberately disposable. Vercel gives each function instance a
read-only filesystem with a writable /tmp that disappears with the instance, so
the database lives there: SQLite, migrated and seeded on cold start, reset every
time a new instance spins up. That is the point — a preview is for clicking
through a branch, not for keeping anything.

Every setting below goes through the environment variables config/settings.py
already documents, and every one uses setdefault, so anything configured on the
Vercel project wins. Point DATABASE_URL at a real database and the ephemeral
SQLite — and the bootstrap that prepares it — step aside entirely.
"""

import os
import pathlib
import secrets
import sys
import traceback

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

# The one writable directory on a Vercel function
RUNTIME_DIR = pathlib.Path(os.environ.get("PREVIEW_RUNTIME_DIR", "/tmp/factory-preview"))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# A real database configured on the project takes precedence; without one the
# preview runs on throwaway SQLite rather than failing to boot.
_EPHEMERAL_DB = not (
    os.environ.get("DATABASE_URL", "").strip()
    or os.environ.get("SUPABASE_DB_HOST", "").strip()
)
if _EPHEMERAL_DB:
    os.environ.setdefault("USE_SQLITE", "1")
    os.environ.setdefault("SQLITE_PATH", str(RUNTIME_DIR / "factory.sqlite3"))

# There is nowhere to collect static files into, so WhiteNoise serves them
# straight from the staticfiles finders: no collectstatic, no manifest to miss,
# and no compression pass holding up every cold start.
os.environ.setdefault("DJANGO_STATIC_FROM_FINDERS", "1")

# A leading dot covers every preview subdomain, and settings.py derives
# CSRF_TRUSTED_ORIGINS from it — which "*" cannot do, since no host can be
# trusted for CSRF. Without this the login form is rejected.
os.environ.setdefault("DJANGO_ALLOWED_HOSTS", ".vercel.app")
# Vercel terminates TLS ahead of the function, so the scheme arrives in a header
os.environ.setdefault("DJANGO_BEHIND_PROXY", "1")
os.environ.setdefault("DJANGO_SECURE_COOKIES", "1")
# Off, like production. A preview URL is reachable by anyone who has the link
# unless Vercel's Deployment Protection is on, and Django's debug pages print
# settings and source. Diagnosis goes to the function log instead, which only
# the project's own members can read. Set DJANGO_DEBUG=1 on the Vercel project
# when a page needs taking apart.
os.environ.setdefault("DJANGO_DEBUG", "0")

RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

from django.core.wsgi import get_wsgi_application  # noqa: E402  (after the env)

application = get_wsgi_application()


def _seed_preview_user():
    """Create one sign-in for the preview, with the manager's permissions.

    Only ever runs against the ephemeral database, and only when it holds no
    users at all, so it cannot touch or overwrite a real account.
    """
    from django.contrib.auth.models import Group

    from core.models import User

    if User.objects.exists():
        return

    username = os.environ.get("PREVIEW_ADMIN_USERNAME", "admin")
    # A literal default here would be a published password: this file is in a
    # public repository, so anyone could read it and sign in to the preview.
    # Set PREVIEW_ADMIN_PASSWORD on the Vercel project and it is used as given;
    # otherwise each instance invents its own and writes it to the function log,
    # which only the project's own members can read.
    password = os.environ.get("PREVIEW_ADMIN_PASSWORD", "").strip()
    if not password:
        password = secrets.token_urlsafe(12)
        sys.stderr.write(
            f"preview sign-in generated for this instance: {username} / {password}\n"
            "set PREVIEW_ADMIN_PASSWORD on the Vercel project to pin it instead\n"
        )

    user = User.objects.create_user(username, password, full_name="Preview Admin")
    # The group the migrations create; it carries every permission
    manager = Group.objects.filter(name="مدير").first()
    if manager:
        user.groups.add(manager)


def _bootstrap():
    """Prepare the throwaway database, once per instance.

    The marker file makes it a no-op for every request after the first. It is
    skipped entirely when a real database is configured: migrating somebody's
    production data from a preview function is not this file's business.
    """
    if not _EPHEMERAL_DB:
        return
    marker = RUNTIME_DIR / ".bootstrapped"
    if marker.exists():
        return

    from django.core.management import call_command

    call_command("migrate", verbosity=0, interactive=False)
    _seed_preview_user()
    marker.touch()


try:
    _bootstrap()
except Exception:  # noqa: BLE001 — a dead cold start must still say something
    # The traceback goes to the function log, never to the response: the URL is
    # reachable by anyone who has it unless Deployment Protection is on, and a
    # stack trace names paths, settings and versions.
    sys.stderr.write(f"preview bootstrap failed\n{traceback.format_exc()}")

    def application(environ, start_response):  # noqa: F811
        """Say the preview failed to start, rather than time out blankly."""
        body = (
            "This preview could not prepare its throwaway database and is not "
            "running. The reason is in the deployment's function log on Vercel.\n"
        ).encode()
        start_response(
            "500 Internal Server Error",
            [("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(body)))],
        )
        return [body]


# Vercel's Python runtime looks for `app`
app = application
