"""Publish the 2027 Hijrī observance calendar and subscription feeds."""

from pathlib import Path

from flask import Blueprint, Response, abort, current_app, jsonify, render_template, request

from webapp.services.observances import ROOT, SCHOLARS, TORONTO_CELL, calendar_feed, read_confirmations, schedule

observances_bp = Blueprint("observances", __name__)


def schedule_for(cell):
    if not 0 <= cell < 64800:
        abort(404)
    announcements = Path(current_app.config.get("OBSERVANCE_CONFIRMATIONS", ROOT / "confirmations.json"))
    try:
        return schedule(cell, read_confirmations(announcements))
    except (OSError, TypeError, ValueError, KeyError):
        current_app.logger.exception("Could not resolve observance calendar for cell %s", cell)
        abort(503)


def revalidate(response):
    response.add_etag()
    response.cache_control.no_cache = True
    return response.make_conditional(request)


@observances_bp.get("/calendar")
def page():
    return revalidate(Response(render_template("observances.html", snapshot=schedule_for(TORONTO_CELL)),
                               mimetype="text/html"))


@observances_bp.get("/api/islamic-calendar/2027/<int:cell>")
def calendar_data(cell):
    return revalidate(jsonify(schedule_for(cell)))


@observances_bp.get("/calendar/2027/<scholar>/<int:cell>.ics")
def subscribe(scholar, cell):
    if scholar not in SCHOLARS:
        abort(404)
    body = calendar_feed(cell, scholar, schedule_for(cell))
    response = Response(body, content_type="text/calendar; charset=utf-8")
    filename = f"islamic-calendar-2027-{scholar}-{cell}.ics"
    disposition = "attachment" if "download" in request.args else "inline"
    response.headers["Content-Disposition"] = f'{disposition}; filename="{filename}"'
    return revalidate(response)
