"""Scheduled jobs: alerts, daily summary, recurring expenses, customer reminders. Providers are mocked."""
from datetime import datetime, timedelta
from decimal import Decimal as D
from unittest import mock

from django.core import mail
from django.utils import timezone

from core.models import Business, Notification
from crm.models import Customer
from expenses.models import Expense, ExpenseCategory
from notify.jobs import run_for_business
from notify.models import OutboundMessage
from sales.models import Sale

from .test_flows import Base


def at(y, m, d, h):
    return timezone.make_aware(datetime(y, m, d, h, 0))


class FakeResp:
    status_code = 201
    content = b"x"

    def json(self):
        return {"SMSMessageData": {"Recipients": [{"status": "Success", "messageId": "ATX1"}]}}


class JobTests(Base):
    def setUp(self):
        super().setUp()
        self.b = Business.objects.get(pk=self.business_id)
        r = self.c.put("/api/notifications/settings/", {"email_enabled": True, "recipient_emails": "owner@example.com",
                                                        "sms_enabled": True, "recipient_phones": "0711000000",
                                                        "sms_username": "sandbox", "sms_api_key": "k"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertNotIn("sms_api_key", r.data)
        self.assertTrue(r.data["has_sms_api_key"])

    @mock.patch("notify.channels.requests.post", return_value=FakeResp())
    def test_low_stock_and_summary_sent_once(self, post):
        p = self.product(reorder_level="10", opening_stock="5")
        self.checkout([{"product": p["id"], "quantity": 1}], [{"method": "cash", "amount": "320"}])
        now = timezone.localtime().replace(hour=21)
        run_for_business(self.b, now)
        run_for_business(self.b, now)  # second run the same day sends nothing new
        kinds = list(Notification.objects.values_list("kind", flat=True))
        self.assertEqual(sorted(kinds), ["daily_summary", "low_stock"])
        summary = Notification.objects.get(kind="daily_summary")
        self.assertIn("KSh 320", summary.title)
        self.assertEqual(len(mail.outbox), 2)
        sms = OutboundMessage.objects.filter(channel="sms")
        self.assertEqual(sms.count(), 2)
        self.assertTrue(all(m.status == "sent" for m in sms))
        self.assertEqual(post.call_args.kwargs["data"]["to"], "+254711000000")

    def test_summary_waits_for_configured_hour(self):
        run_for_business(self.b, timezone.localtime().replace(hour=10))
        self.assertFalse(Notification.objects.filter(kind="daily_summary").exists())

    def test_recurring_expense_creates_due_copies(self):
        cat = ExpenseCategory.objects.filter(business=self.b).first()
        today = timezone.localdate()
        start = today.replace(day=1) - timedelta(days=62)
        rent = Expense.objects.create(business=self.b, branch_id=self.branch_id, category=cat, description="Rent", amount=D("30000"),
                                      date=start, recurrence="monthly", status="approved", recorded_by=self.b.users.first())
        run_for_business(self.b, timezone.localtime().replace(hour=8))
        copies = Expense.objects.filter(recurring_parent=rent).order_by("date")
        self.assertEqual(copies.count(), 2)  # two months have passed since the first rent
        self.assertTrue(all(e.status == "pending" for e in copies))
        rent.refresh_from_db()
        self.assertGreater(rent.next_due, today)
        run_for_business(self.b, timezone.localtime().replace(hour=8))
        self.assertEqual(Expense.objects.filter(recurring_parent=rent).count(), 2)

    @mock.patch("notify.channels.requests.post", return_value=FakeResp())
    def test_customer_reminder(self, post):
        cust = Customer.objects.create(business=self.b, name="Mary Wanjiru", phone="0722111222", credit_limit=D("5000"))
        p = self.product()
        self.checkout([{"product": p["id"], "quantity": 1}], [], customer=cust.pk)
        r = self.c.post("/api/messages/remind_customer/", {"customer": cust.pk}, format="json")
        self.assertEqual(r.data["status"], "sent", r.data)
        self.assertIn("KSh 320", r.data["body"])
        self.assertEqual(post.call_args.kwargs["data"]["to"], "+254722111222")
        # automatic reminders for overdue accounts
        Sale.objects.filter(customer=cust).update(due_date=timezone.localdate() - timedelta(days=3))
        self.c.put("/api/notifications/settings/", {"customer_reminders": True}, format="json")
        run_for_business(self.b, timezone.localtime().replace(hour=10))
        self.assertEqual(OutboundMessage.objects.filter(kind="debt_reminder").count(), 2)
