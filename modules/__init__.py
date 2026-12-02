"""Feature modules. Each module is a Flask blueprint; register_modules wires them into the app."""
from flask import send_from_directory, current_app, make_response


def register_modules(app, csrf):
    from modules import (account, admin_tools, billing, ipd, lab, notifications, pharmacy, reception, records,
                         reviews, schedule, telemed)

    for module in (account, admin_tools, billing, ipd, lab, notifications, pharmacy, reception, records, reviews,
                   schedule, telemed):
        app.register_blueprint(module.bp)

    # Server-to-server endpoints authenticate with signatures / secrets instead of CSRF tokens
    csrf.exempt(billing.razorpay_webhook)
    notifications.register_cli(app)

    @app.route('/manifest.webmanifest')
    def pwa_manifest():
        resp = make_response(send_from_directory(current_app.static_folder, 'manifest.webmanifest'))
        resp.headers['Content-Type'] = 'application/manifest+json'
        return resp

    @app.route('/service-worker.js')
    def service_worker():
        resp = make_response(send_from_directory(current_app.static_folder, 'service-worker.js'))
        resp.headers['Content-Type'] = 'application/javascript'
        resp.headers['Service-Worker-Allowed'] = '/'
        resp.headers['Cache-Control'] = 'no-cache'
        return resp
