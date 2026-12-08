from rest_framework import serializers

from agentic.models import AgentConversation, AgentMessage, AgentTurn


class AgentMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentMessage
        fields = ["id", "role", "kind", "content", "questions", "proposal", "run", "created_at"]


class AgentTurnSerializer(serializers.ModelSerializer):
    """A turn; `result` once it is done: the two new messages and the brief of the conversation."""

    result = serializers.SerializerMethodField()

    class Meta:
        model = AgentTurn
        fields = ["id", "status", "text", "steps", "error", "created_at", "finished_at", "result"]

    def get_result(self, turn):
        if turn.status != AgentTurn.Status.DONE or turn.reply_id is None:
            return None
        return {
            "user_message": AgentMessageSerializer(turn.user_message).data,
            "reply": AgentMessageSerializer(turn.reply).data,
            "brief": turn.conversation.brief,
        }


class AgentConversationSerializer(serializers.ModelSerializer):
    messages = AgentMessageSerializer(many=True, read_only=True)
    #: The turn being answered now (agentic/turns.py), e.g. after a reload of the page; else null.
    running_turn = serializers.SerializerMethodField()

    class Meta:
        model = AgentConversation
        fields = ["id", "created_at", "brief", "messages", "running_turn"]

    def get_running_turn(self, conversation):
        turn = self.context.get("running_turn")
        return AgentTurnSerializer(turn).data if turn else None


class AgentInputSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=2000, trim_whitespace=True)
