from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import HasPermissionCode, require
from crm.models import Customer

from .channels import alert, message_customer, settings_for
from .jobs import run_for_business
from .models import NotificationSettings, OutboundMessage

SECRETS = ("sms_api_key", "whatsapp_token")


class NotificationSettingsSerializer(serializers.ModelSerializer):
    sms_api_key = serializers.CharField(write_only=True, required=False, allow_blank=True)
    whatsapp_token = serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_sms_api_key = serializers.SerializerMethodField()
    has_whatsapp_token = serializers.SerializerMethodField()

    class Meta:
        model = NotificationSettings
        exclude = ["id", "business"]

    def get_has_sms_api_key(self, o):
        return bool(o.sms_api_key)

    def get_has_whatsapp_token(self, o):
        return bool(o.whatsapp_token)

    def validate_summary_hour(self, v):
        if v > 23:
            raise serializers.ValidationError("Use an hour from 0 to 23.")
        return v

    def update(self, instance, validated):
        for f in SECRETS:
            if not validated.get(f):
                validated.pop(f, None)
        return super().update(instance, validated)


class NotificationSettingsView(APIView):
    permission_classes = [HasPermissionCode]

    def get(self, request):
        require(request, "settings.manage")
        return Response(NotificationSettingsSerializer(settings_for(request.business)).data)

    def put(self, request):
        require(request, "settings.manage")
        s = NotificationSettingsSerializer(settings_for(request.business), data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return Response(s.data)

    patch = put

    def post(self, request):
        """Send a test alert through every enabled channel and return what happened."""
        require(request, "settings.manage")
        before = OutboundMessage.objects.filter(business=request.business).values_list("id", flat=True).order_by("-id").first() or 0
        alert(request.business, kind="test", title="Test alert from Ciron",
              message="If you can read this, alerts reach you on this channel.")
        sent = OutboundMessage.objects.filter(business=request.business, id__gt=before)
        return Response({"messages": OutboundMessageSerializer(sent, many=True).data})


class OutboundMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = OutboundMessage
        fields = ["id", "channel", "kind", "to", "subject", "body", "status", "error", "created_at", "sent_at"]


class OutboundMessageViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    permission_classes = [HasPermissionCode]
    serializer_class = OutboundMessageSerializer
    queryset = OutboundMessage.objects.all()
    filterset_fields = ["channel", "status", "kind"]
    search_fields = ["to", "body"]
    permission_map = {"list": "settings.manage", "remind_customer": "customers.view", "run_now": "settings.manage"}

    def get_queryset(self):
        return super().get_queryset().filter(business=self.request.business)

    @action(detail=False, methods=["post"])
    def remind_customer(self, request):
        """Send a balance reminder SMS to one customer now: {customer, message?}."""
        c = Customer.objects.filter(business=request.business, pk=request.data.get("customer")).first()
        if c is None:
            raise ValidationError({"customer": "Customer not found."})
        if not c.phone:
            raise ValidationError("This customer has no phone number.")
        if c.balance <= 0:
            raise ValidationError("This customer owes nothing.")
        body = request.data.get("message") or (
            f"Dear {c.name.split()[0]}, your balance with {request.business.name} is KSh {c.balance:,.0f}. "
            f"Kindly pay at your earliest convenience. Thank you.")
        msg = message_customer(request.business, c, kind="debt_reminder", body=body[:459],
                               channel=request.data.get("channel") or "sms")
        return Response(OutboundMessageSerializer(msg).data)

    @action(detail=False, methods=["post"])
    def run_now(self, request):
        return Response(run_for_business(request.business))
