"""Vercel entry point.

Imports the real app. If startup fails, serves a plain page that names the cause, so a
misconfigured deploy says what to fix instead of Vercel's generic FUNCTION_INVOCATION_FAILED.
"""
import logging
import re
import traceback


def _load_app():
    try:
        from app import app as real_app
        return real_app
    except Exception as exc:  # pragma: no cover - exercised only on broken deploys
        from flask import Flask
        from markupsafe import escape

        logging.getLogger(__name__).error('App failed to start:\n%s', traceback.format_exc())
        if type(exc).__name__ == 'ConfigError':  # don't re-import config: it would raise again
            reason = str(exc)
        else:
            # Show only the error type and a short message, with any credentials in URLs masked
            reason = re.sub(r'://[^@\s/]+@', '://***@', f'{type(exc).__name__}: {exc}')[:300]

        fallback_app = Flask(__name__)

        @fallback_app.route('/', defaults={'path': ''})
        @fallback_app.route('/<path:path>')
        def startup_error(path):
            return (
                f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>Upchaar360 is not configured</title>'
                f'<style>body{{font-family:system-ui,sans-serif;max-width:640px;margin:15vh auto;padding:0 1rem;'
                f'color:#0f172a}}code{{background:#f1f5f9;padding:2px 6px;border-radius:4px}}</style></head><body>'
                f'<h1 style="color:#2563eb">Upchaar360 could not start</h1><p><strong>{escape(reason)}</strong></p>'
                f'<p>Fix this in Vercel under <code>Project &rarr; Settings &rarr; Environment Variables</code>, '
                f"then redeploy. Full details are in the deployment's Runtime Logs.</p></body></html>"
            ), 503

        return fallback_app


app = _load_app()
