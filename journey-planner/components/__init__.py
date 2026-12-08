"""Fachkomponenten, die aus dem Routenrechner herausgelöst sind.

Jede Komponente kapselt eine Fähigkeit mit einer externen Datenquelle oder
einer festen Formel, hat typisierte Eingaben und Ergebnisse und eigene Tests
ohne Netz. Keine von ihnen kennt Django; aufrufbar sind sie

* als Python-Schnittstelle (dieses Paket),
* über HTTP unter ``/components/…`` des Journey Planners (planner/component_views.py),
* als MCP-Werkzeug über den MCP-Server (mcp-server/).

    cities      die bekannten Städte mit Zeitzone, Flughafen und Terminal (Referenzdaten)
    geocoding   Adresse -> Koordinaten (Photon, oder fest für Tests)
    transit     Verbindungen im Nahverkehr aus dem Fahrplan (Transitous)
    taxi        Taxifahrt als Schätzung aus einer festen Formel
    places      Sehenswürdigkeiten, Restaurants, Unterkünfte (Places Service)
    flights     Flüge (Flight Service, Beispielflüge als Ersatz)

Der Routenrechner (planner/) kombiniert ihre Ergebnisse: er bildet Paare aus
Hin- und Rückflug, wählt und bewertet die Wege vor Ort und rechnet die Reise
von Tür zu Tür. Er kennt die Komponenten nur über die Schnittstellen in
planner/ports.py.

Tests ohne Django:  python -m unittest discover -s components -t .
"""
