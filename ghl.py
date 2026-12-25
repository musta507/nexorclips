"""GoHighLevel (HighLevel) por su API: lo justo para llevar a la ficha de un contacto el estado de su reserva.
La clave (Private Integration de la subcuenta) va en Railway como GHL_TOKEN. Permisos que necesita: contacts.readonly,
contacts.write y calendars/events.write. Con esa clave la subcuenta sale sola: no se manda locationId."""
import os

import requests

API = "https://services.leadconnectorhq.com"
VERSION = (os.environ.get("GHL_API_VERSION", "") or "v4").strip()
TOKEN = (os.environ.get("GHL_TOKEN", "") or "").strip()


class GhlError(Exception):
    """retry=True: fallo de paso (red, límite de peticiones, caída suya); se vuelve a intentar solo."""

    def __init__(self, msg, code=0, retry=False):
        super().__init__(msg)
        self.code, self.retry = code, retry


def call(method, path, **kw):
    try:
        r = requests.request(method, API + path, timeout=12, headers={
            "Authorization": f"Bearer {TOKEN}", "Version": VERSION, "Accept": "application/json"}, **kw)
    except requests.RequestException as e:
        raise GhlError(f"sin conexión ({type(e).__name__})", retry=True) from None
    if r.status_code == 429 or r.status_code >= 500:
        raise GhlError(f"GoHighLevel respondió {r.status_code}", r.status_code, retry=True)
    if r.status_code in (401, 403):
        raise GhlError("la clave no vale o le falta un permiso", r.status_code)
    if r.status_code >= 400:
        raise GhlError(f"GoHighLevel respondió {r.status_code}", r.status_code)
    try:
        return r.json()
    except ValueError:
        return {}


def find_contact(email="", phone=""):
    """El id de la ficha con ese correo o, si no, con ese teléfono. Vacío si no está (no se crea)."""
    for key, val in (("email", email), ("number", phone)):
        if val:
            d = call("GET", "/contacts/search/duplicate", params={key: val})
            cid = ((d if isinstance(d, dict) else {}).get("contact") or {}).get("id")
            if cid:
                return str(cid)
    return ""


def set_tag(contact_id, tag, others):
    """Deja en la ficha solo la etiqueta del estado de ahora: quita las de los otros estados y pone la suya."""
    call("POST", f"/contacts/{contact_id}/tags/remove", json={"tags": list(others)})
    call("POST", f"/contacts/{contact_id}/tags", json={"tags": [tag]})


def set_appointment(event_id, status):
    call("PUT", f"/calendars/events/appointments/{event_id}", json={"appointmentStatus": status})
