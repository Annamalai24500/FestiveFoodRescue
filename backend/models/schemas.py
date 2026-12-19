from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class StorageCondition(str, Enum):
    ROOM_TEMPERATURE = "room_temperature"
    REFRIGERATED = "refrigerated"
    KEPT_HOT = "kept_hot"
    UNKNOWN = "unknown"


FoodCategory = Literal["vegetarian", "non_vegetarian", "mixed", "unknown"]


class FoodItem(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    category: Literal["veg", "non_veg", "uncertain"]
    visible_observations: list[str] = Field(default_factory=list)
    possible_ingredients: list[str] = Field(default_factory=list)
    possible_allergens: list[str] = Field(default_factory=list)
    estimated_quantity_kg: Optional[float] = None
    estimated_servings: Optional[int] = None
    confidence: float = Field(ge=0, le=1)


class FoodAnalysis(BaseModel):
    items: list[FoodItem]
    uncertainty: str
    requires_donor_confirmation: bool = True
    is_mock: bool = False


class SafetyAssessment(BaseModel):
    status: Literal["ELIGIBLE_FOR_MATCHING", "NEEDS_REVIEW", "NOT_ELIGIBLE"]
    reasons: list[str]
    warnings: list[str] = Field(default_factory=list)
    required_action: Optional[str] = None
    guidance_scope: str = "Conservative screening only; this is not a food-safety guarantee."


class Location(BaseModel):
    address: str = Field(min_length=5, max_length=300)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)


class DonorSubmission(BaseModel):
    food_name: Optional[str] = Field(default=None, max_length=100)
    category: FoodCategory
    quantity: float = Field(gt=0, le=10000)
    unit: Literal["kg", "servings"]
    prepared_at: datetime
    storage_condition: StorageCondition
    storage_temperature_c: Optional[float] = Field(default=None, ge=-50, le=150)
    handling_continuous: Optional[bool] = None
    pickup_location: Location
    pickup_deadline: datetime
    donor_name: str = Field(min_length=2, max_length=100)
    donor_contact: str = Field(min_length=5, max_length=100)
    handling_notes: str = Field(default="", max_length=1000)
    image_key: Optional[str] = None

    @field_validator("donor_contact")
    @classmethod
    def validate_donor_contact(cls, value: str) -> str:
        import re
        value = value.strip()
        email = re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value)
        phone = re.fullmatch(r"\+?[0-9\s().-]{7,20}", value)
        digits = sum(character.isdigit() for character in value)
        if not email and not (phone and 7 <= digits <= 15):
            raise ValueError("Enter a valid phone number or email address.")
        return value

    @model_validator(mode="after")
    def deadline_after_preparation(self):
        prepared = self.prepared_at.astimezone().replace(tzinfo=None) if self.prepared_at.tzinfo else self.prepared_at
        deadline = self.pickup_deadline.astimezone().replace(tzinfo=None) if self.pickup_deadline.tzinfo else self.pickup_deadline
        if deadline <= prepared:
            raise ValueError("Pickup deadline must be after preparation time.")
        return self


class Match(BaseModel):
    ngo_id: str
    ngo_name: str
    address: str
    distance_km: float
    available_capacity_kg: float
    reasons: list[str]
    contact: str


class DonationCreate(BaseModel):
    submission: DonorSubmission
    image_data: str
    image_content_type: Literal["image/jpeg", "image/png", "image/webp"]
    selected_ngo_id: str
    analysis: FoodAnalysis
    safety: SafetyAssessment


class AnalysisPreview(BaseModel):
    analysis: FoodAnalysis
    safety: SafetyAssessment
    matches: list[Match]
    resolved_pickup_location: Location
    pickup_brief: Optional[str] = None


class NGOAction(BaseModel):
    actor_name: str = Field(min_length=2, max_length=100)
    ngo_id: str = Field(min_length=2, max_length=100)


class StatusAction(BaseModel):
    actor_name: str = Field(min_length=2, max_length=100)
    target_status: Literal["PICKED_UP", "DELIVERED"]


class DonationRecord(BaseModel):
    id: str
    reference: str
    status: Literal["OPEN", "ACCEPTED", "PICKED_UP", "DELIVERED", "REJECTED", "EXPIRED"]
    created_at: datetime
    updated_at: datetime
    submission: DonorSubmission
    image_url: Optional[str] = None
    analysis: FoodAnalysis
    safety: SafetyAssessment
    matched_ngo: Match
    volunteer: Optional[dict] = None
    pickup_brief: str
    events: list[dict] = Field(default_factory=list)


class ActionRequest(BaseModel):
    actor_name: str = Field(min_length=2, max_length=100)
    actor_contact: Optional[str] = Field(default=None, max_length=100)
    reason: Optional[str] = Field(default=None, max_length=500)


class DashboardStats(BaseModel):
    total_donations: int
    awaiting_acceptance: int
    active_pickups: int
    completed_deliveries: int
    estimated_meals_rescued: int
    ngo_activity: list[dict]
    recent_activity: list[dict]
