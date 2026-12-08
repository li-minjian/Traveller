from django.urls import path

from agentic import views

urlpatterns = [
    path("agent-conversations/", views.AgentConversationCreateView.as_view(), name="agent-conversation-list"),
    path("agent-conversations/<uuid:pk>/", views.AgentConversationDetailView.as_view(),
         name="agent-conversation-detail"),
    path("agent-conversations/<uuid:pk>/messages/", views.AgentMessageCreateView.as_view(),
         name="agent-conversation-messages"),
    path("agent-conversations/<uuid:pk>/turns/<uuid:turn_id>/", views.AgentTurnDetailView.as_view(),
         name="agent-conversation-turn"),
]
