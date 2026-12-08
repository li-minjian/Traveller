from django.urls import path, re_path

from planner import component_views, views

urlpatterns = [
    path("health", views.health, name="health"),
    path("plan", views.PlanView.as_view(), name="plan"),
    path("places", views.places, name="places"),
    path("geocode", views.GeocodeView.as_view(), name="geocode"),
    path("local-route", views.LocalRouteView.as_view(), name="local-route"),
    path("place-search", views.PlaceSearchView.as_view(), name="place-search"),
    path("trip", views.TripView.as_view(), name="trip"),
    # Each component on its own (planner/component_views.py, docs/PLANNER_COMPONENTS.md).
    path("components", component_views.overview, name="components"),
    path("components/geocoding", component_views.GeocodingView.as_view(), name="component-geocoding"),
    path("components/transit", component_views.TransitView.as_view(), name="component-transit"),
    path("components/taxi", component_views.TaxiView.as_view(), name="component-taxi"),
    path("components/places", component_views.PlacesView.as_view(), name="component-places"),
    path("components/flights", component_views.FlightsView.as_view(), name="component-flights"),
    re_path(r"^", views.not_found),
]

handler404 = "planner.views.not_found"
handler500 = "planner.views.server_error"
