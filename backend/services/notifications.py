"""Optional SNS event publishing; messages intentionally contain no donor PII."""

import json
import logging
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from backend.config import settings


logger = logging.getLogger(__name__)


class SNSNotificationService:
    def __init__(
        self,
        *,
        enabled: bool | None = None,
        topic_arn: str | None = None,
        aws_region: str | None = None,
        aws_profile: str | None = None,
        client: Any | None = None,
    ):
        self.enabled = settings.sns_enabled if enabled is None else enabled
        self.topic_arn = settings.sns_topic_arn if topic_arn is None else topic_arn
        self.aws_region = aws_region or settings.aws_region
        self.aws_profile = settings.aws_profile if aws_profile is None else aws_profile
        self.client = client

    def _sns_client(self):
        if self.client is None:
            session = boto3.Session(profile_name=self.aws_profile, region_name=self.aws_region)
            self.client = session.client("sns")
        return self.client

    def publish_event(
        self,
        *,
        event_type: str,
        donation_id: str,
        current_status: str,
        food_category: str,
        timestamp: str,
    ) -> bool:
        """Publish a minimal event. Failures are logged and never raised to workflow code."""
        if not self.enabled:
            return False
        if not self.topic_arn:
            logger.error("SNS is enabled but SNS_TOPIC_ARN is empty; event %s was not published", event_type)
            return False

        message = {
            "event_type": event_type,
            "donation_id": donation_id,
            "current_status": current_status,
            "food_category": food_category,
            "timestamp": timestamp,
        }
        try:
            self._sns_client().publish(
                TopicArn=self.topic_arn,
                Subject="Festive Food Rescue update",
                Message=json.dumps(message, separators=(",", ":")),
            )
            return True
        except (BotoCoreError, ClientError):
            logger.exception("SNS publish failed for event %s on donation %s", event_type, donation_id)
            return False
        except Exception:
            # Keep a notification adapter failure from changing an already committed donation state.
            logger.exception("Unexpected notification failure for event %s on donation %s", event_type, donation_id)
            return False


notification_service = SNSNotificationService()
