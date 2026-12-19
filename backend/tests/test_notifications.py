import json
from unittest.mock import Mock

from botocore.exceptions import ClientError

from backend.services.notifications import SNSNotificationService


def test_sns_publishes_all_five_minimal_event_types():
    client = Mock()
    service = SNSNotificationService(enabled=True, topic_arn="arn:aws:sns:us-east-1:123456789012:demo", client=client)
    event_types = [
        "DONATION_CONFIRMED",
        "NGO_ACCEPTED_DONATION",
        "VOLUNTEER_CLAIMED_PICKUP",
        "FOOD_PICKED_UP",
        "FOOD_DELIVERED",
    ]

    for event_type in event_types:
        assert service.publish_event(
            event_type=event_type,
            donation_id="donation-demo",
            current_status="OPEN",
            food_category="vegetarian",
            timestamp="2026-12-18T10:30:00",
        ) is True

    assert client.publish.call_count == 5
    for call, event_type in zip(client.publish.call_args_list, event_types):
        args = call.kwargs
        assert args["TopicArn"] == "arn:aws:sns:us-east-1:123456789012:demo"
        message = json.loads(args["Message"])
        assert message == {
            "event_type": event_type,
            "donation_id": "donation-demo",
            "current_status": "OPEN",
            "food_category": "vegetarian",
            "timestamp": "2026-12-18T10:30:00",
        }
        assert set(message) == {"event_type", "donation_id", "current_status", "food_category", "timestamp"}


def test_sns_disabled_mode_does_not_create_or_call_client():
    client = Mock()
    service = SNSNotificationService(enabled=False, topic_arn="arn:aws:sns:us-east-1:123456789012:demo", client=client)
    assert service.publish_event(
        event_type="DONATION_CONFIRMED", donation_id="donation-demo", current_status="OPEN",
        food_category="vegetarian", timestamp="now",
    ) is False
    client.publish.assert_not_called()


def test_sns_publish_failure_is_logged_and_returned_without_raising(caplog):
    client = Mock()
    client.publish.side_effect = ClientError(
        {"Error": {"Code": "AuthorizationError", "Message": "not authorized"}}, "Publish",
    )
    service = SNSNotificationService(enabled=True, topic_arn="arn:aws:sns:us-east-1:123456789012:demo", client=client)
    assert service.publish_event(
        event_type="DONATION_CONFIRMED", donation_id="donation-demo", current_status="OPEN",
        food_category="vegetarian", timestamp="now",
    ) is False
    assert "SNS publish failed" in caplog.text
