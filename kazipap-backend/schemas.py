"""Request models and field-level validation for the KAZIPAP API."""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

PHONE_RE = re.compile(r"^(?:\+?254|0)([17]\d{8})$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ID_RE = re.compile(r"^\d{7,8}$")
MPESA_RE = re.compile(r"^[A-Z0-9]{8,12}$")


def normalize_phone(value):
    digits = re.sub(r"[\s\-()]", "", str(value or ""))
    match = PHONE_RE.fullmatch(digits)
    if not match:
        raise ValueError("Enter a valid Kenyan mobile number, for example 0712 345 678.")
    return "0" + match.group(1)


def normalize_email(value):
    email = str(value or "").strip().lower()
    if not email:
        return None
    if len(email) > 254 or not EMAIL_RE.fullmatch(email):
        raise ValueError("Enter a valid email address.")
    return email


def _check_password(value):
    if value is None or value == "":
        return None
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if len(value) > 128:
        raise ValueError("Password is too long.")
    return value


def _check_photo(value):
    if not value:
        return None
    if not value.startswith("data:image/"):
        raise ValueError("Photo must be an image.")
    if len(value) > 400_000:
        raise ValueError("Photo is too large.")
    return value


def _age(dob):
    today = date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


class RefereeIn(BaseModel):
    name: str
    rel: str
    phone: str
    village: str

    @field_validator("name", "rel", "village")
    @classmethod
    def not_blank(cls, value):
        value = str(value or "").strip()
        if not value:
            raise ValueError("This field is required.")
        return value

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        return normalize_phone(value)


class WorkerRegister(BaseModel):
    name: str
    idNo: str
    dob: date
    gender: Literal["Female", "Male", "Other"]
    phone: str
    alt: str | None = None
    langs: str
    edu: str
    ward: str
    landmark: str | None = ""
    elder: str
    elderPhone: str
    roles: list[str] = Field(min_length=1)
    eng: list[str] = Field(min_length=1)
    skills: str
    years: int = Field(ge=0, le=60)
    pastWork: str | None = ""
    pastEmployer: str | None = ""
    pastEmployerPhone: str | None = ""
    lic: list[str] = Field(default_factory=list)
    pay: int = Field(ge=0)
    avail: str
    refs: list[RefereeIn]
    photo: str | None = None
    idPhoto: str | None = None
    consent: bool
    sign: str
    password: str | None = None
    email: str | None = None

    @field_validator("name", "skills", "ward", "elder", "avail", "langs", "edu")
    @classmethod
    def required_text(cls, value):
        value = str(value or "").strip()
        if not value:
            raise ValueError("This field is required.")
        return value

    @field_validator("idNo")
    @classmethod
    def id_ok(cls, value):
        value = str(value or "").strip()
        if not ID_RE.fullmatch(value):
            raise ValueError("Enter a National ID number with 7 or 8 digits.")
        return value

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        return normalize_phone(value)

    @field_validator("alt", "pastEmployerPhone")
    @classmethod
    def optional_phone(cls, value):
        if not value:
            return None
        return normalize_phone(value)

    @field_validator("password")
    @classmethod
    def password_ok(cls, value):
        return _check_password(value)

    @field_validator("email")
    @classmethod
    def email_ok(cls, value):
        return normalize_email(value)

    @field_validator("photo", "idPhoto")
    @classmethod
    def photo_ok(cls, value):
        return _check_photo(value)

    @field_validator("sign")
    @classmethod
    def sign_ok(cls, value):
        value = str(value or "").strip()
        if len(value) < 3:
            raise ValueError("Type your full name as your signature.")
        return value

    @model_validator(mode="after")
    def cross_field(self):
        if self.name.split() and len([p for p in self.name.split(" ") if p]) < 2:
            raise ValueError("Enter your full name, at least two names.")
        if _age(self.dob) < 18:
            raise ValueError("You must be 18 or older to register.")
        if not self.consent:
            raise ValueError("Consent is required to register.")
        if len(self.refs) != 2:
            raise ValueError("Provide exactly two referees.")
        first, second = self.refs
        if first.phone == second.phone:
            raise ValueError("The two referees must have different phone numbers.")
        if self.phone in (first.phone, second.phone):
            raise ValueError("A referee cannot use your own phone number.")
        return self


class EmployerRegister(BaseModel):
    type: Literal["Individual", "Business", "Institution", "Contractor"]
    name: str
    idno: str
    contact: str
    phone: str
    email: str | None = None
    address: str
    pin: str | None = ""
    password: str | None = None
    roles: list[str] = Field(min_length=1)
    engage: str
    agree: bool
    sign: str

    @field_validator("name", "contact", "address", "idno", "engage")
    @classmethod
    def required_text(cls, value):
        value = str(value or "").strip()
        if not value:
            raise ValueError("This field is required.")
        return value

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        return normalize_phone(value)

    @field_validator("email")
    @classmethod
    def email_ok(cls, value):
        return normalize_email(value)

    @field_validator("password")
    @classmethod
    def password_ok(cls, value):
        return _check_password(value)

    @field_validator("sign")
    @classmethod
    def sign_ok(cls, value):
        value = str(value or "").strip()
        if len(value) < 3:
            raise ValueError("Type your name as your signature.")
        return value

    @model_validator(mode="after")
    def cross_field(self):
        if len(self.name) < 2:
            raise ValueError("Enter your name or business name.")
        if len(self.idno) < 5:
            raise ValueError("Enter a valid ID, KRA PIN or registration number.")
        if len(self.address) < 3:
            raise ValueError("Enter your physical address.")
        if not self.agree:
            raise ValueError("You must accept the agreement.")
        if self.password and not self.email:
            raise ValueError("Enter an email to use a password.")
        return self


class EmployerStaffCreate(BaseModel):
    name: str
    phone: str
    password: str | None = None

    @field_validator("name")
    @classmethod
    def name_ok(cls, value):
        value = str(value or "").strip()
        if len(value) < 2:
            raise ValueError("Enter the staff member's name.")
        return value

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        return normalize_phone(value)

    @field_validator("password")
    @classmethod
    def password_ok(cls, value):
        return _check_password(value)


class LegacyUserCreate(BaseModel):
    """Compatibility shape for the original POST /users endpoint."""

    email: str | None = None
    phone: str | None = None
    password: str
    role: Literal["worker", "employer"]

    @field_validator("email")
    @classmethod
    def email_ok(cls, value):
        if not value:
            return None
        return normalize_email(value)

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        if not value:
            return None
        return normalize_phone(value)

    @field_validator("password")
    @classmethod
    def password_ok(cls, value):
        checked = _check_password(value)
        if not checked:
            raise ValueError("Password must be at least 8 characters.")
        return checked

    @model_validator(mode="after")
    def contact_required(self):
        if not self.email and not self.phone:
            raise ValueError("Provide an email or phone number.")
        return self


class LoginRequest(BaseModel):
    email: str | None = None
    phone: str | None = None
    password: str
    totp: str | None = None

    @field_validator("totp")
    @classmethod
    def totp_ok(cls, value):
        if value is None or value == "":
            return None
        value = str(value).strip()
        if not re.fullmatch(r"\d{6}", value):
            raise ValueError("Enter the 6-digit authenticator code.")
        return value

    @field_validator("email")
    @classmethod
    def email_ok(cls, value):
        if not value:
            return None
        return normalize_email(value)

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        if not value:
            return None
        return normalize_phone(value)

    @model_validator(mode="after")
    def contact_required(self):
        if not self.email and not self.phone:
            raise ValueError("Provide an email or phone number.")
        return self


class OtpRequest(BaseModel):
    phone: str

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        return normalize_phone(value)


class OtpVerify(BaseModel):
    phone: str
    code: str
    totp: str | None = None

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        return normalize_phone(value)

    @field_validator("code")
    @classmethod
    def code_ok(cls, value):
        value = str(value or "").strip()
        if not re.fullmatch(r"\d{6}", value):
            raise ValueError("Enter the 6-digit code.")
        return value

    @field_validator("totp")
    @classmethod
    def totp_ok(cls, value):
        if value is None or value == "":
            return None
        value = str(value).strip()
        if not re.fullmatch(r"\d{6}", value):
            raise ValueError("Enter the 6-digit authenticator code.")
        return value


class PasswordChange(BaseModel):
    current_password: str | None = None
    new_password: str

    @field_validator("new_password")
    @classmethod
    def password_ok(cls, value):
        checked = _check_password(value)
        if not checked:
            raise ValueError("Password must be at least 8 characters.")
        return checked


class RequestCreate(BaseModel):
    roleId: str
    service: Literal["Job-based labour", "In-house permanent"]
    skilledN: int = Field(ge=0, le=200)
    unskilledN: int = Field(ge=0, le=200)
    location: str
    start: date
    duration: str
    unit: Literal["day", "month"]
    pay: int = Field(gt=0)
    notes: str | None = ""

    @field_validator("location", "duration")
    @classmethod
    def required_text(cls, value):
        value = str(value or "").strip()
        if not value:
            raise ValueError("This field is required.")
        return value

    @model_validator(mode="after")
    def counts(self):
        if self.skilledN + self.unskilledN < 1:
            raise ValueError("Request at least one worker.")
        if self.start < date.today():
            raise ValueError("Choose a start date from today onward.")
        return self


class AssignmentCreate(BaseModel):
    workerId: str
    rate: int = Field(gt=0)


class AttendanceUpdate(BaseModel):
    days: list[bool]

    @field_validator("days")
    @classmethod
    def six_days(cls, value):
        if len(value) != 6:
            raise ValueError("Attendance must cover six days.")
        return value


class InvoiceCreate(BaseModel):
    requestId: str
    week: date

    @field_validator("week")
    @classmethod
    def monday_only(cls, value):
        if value.weekday() != 0:
            raise ValueError("Week must be a Monday.")
        return value


class PaymentCreate(BaseModel):
    amount: int = Field(gt=0)
    code: str

    @field_validator("code")
    @classmethod
    def code_ok(cls, value):
        value = str(value or "").strip().upper()
        if not MPESA_RE.fullmatch(value):
            raise ValueError("Enter an M-Pesa code of 8 to 12 letters and numbers.")
        return value


class PayoutCreate(BaseModel):
    code: str

    @field_validator("code")
    @classmethod
    def code_ok(cls, value):
        value = str(value or "").strip().upper()
        if not MPESA_RE.fullmatch(value):
            raise ValueError("Enter an M-Pesa code of 8 to 12 letters and numbers.")
        return value


class RoleCreate(BaseModel):
    n: str
    g: int = Field(ge=0, le=2)
    sk: int = Field(ge=0, le=1)
    d: str = ""

    @field_validator("n")
    @classmethod
    def name_ok(cls, value):
        value = str(value or "").strip()
        if len(value) < 2:
            raise ValueError("Enter a role name.")
        return value


class RoleUpdate(BaseModel):
    n: str | None = None
    sk: int | None = Field(default=None, ge=0, le=1)
    d: str | None = None


class RoleHide(BaseModel):
    hide: bool


class SettingsUpdate(BaseModel):
    nea: str | None = None
    email: str | None = None
    address: str | None = None
    hours: str | None = None
    till: str | None = None
    facebook: str | None = None
    instagram: str | None = None
    tiktok: str | None = None
    maps: str | None = None

    @field_validator("email")
    @classmethod
    def email_ok(cls, value):
        if not value:
            return ""
        checked = normalize_email(value)
        return checked or ""

    @field_validator("maps")
    @classmethod
    def maps_ok(cls, value):
        if not value:
            return ""
        if not re.match(r"^https?://", value):
            raise ValueError("Enter a full http(s) link.")
        return value


class ContactCreate(BaseModel):
    name: str
    phone: str
    msg: str

    @field_validator("name", "msg")
    @classmethod
    def required_text(cls, value):
        value = str(value or "").strip()
        if not value:
            raise ValueError("This field is required.")
        return value

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        return normalize_phone(value)


class WorkerProfileUpdate(BaseModel):
    phone: str
    skills: str
    avail: str

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value):
        return normalize_phone(value)

    @field_validator("skills", "avail")
    @classmethod
    def required_text(cls, value):
        value = str(value or "").strip()
        if not value:
            raise ValueError("This field is required.")
        return value


class WorkerStatusUpdate(BaseModel):
    status: Literal["submitted", "referees", "verified", "rejected"]


class RefereeUpdate(BaseModel):
    called: Literal["", "Y", "N"] | None = None
    notes: str | None = None


class EmployerStatusUpdate(BaseModel):
    status: Literal["approved", "rejected"]


class OfferDecision(BaseModel):
    action: Literal["accepted", "declined"]


class ImportRow(BaseModel):
    name: str
    id: str
    phone: str
    dob: str | None = ""
    gender: str | None = ""
    village: str | None = ""
    roles: list[str] = Field(default_factory=list)
    referee1_name: str | None = ""
    referee1_phone: str | None = ""
    referee2_name: str | None = ""
    referee2_phone: str | None = ""

    @field_validator("phone", "referee1_phone", "referee2_phone")
    @classmethod
    def phone_text(cls, value):
        return str(value or "").strip()


class ImportBundle(BaseModel):
    rows: list[ImportRow]


class RefreshRequest(BaseModel):
    refresh_token: str


class RefreshResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_token: str


class EmailVerificationRequest(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def email_ok(cls, value):
        return normalize_email(value)


class EmailVerificationVerify(BaseModel):
    token: str


class TotpEnrollResponse(BaseModel):
    secret: str
    uri: str


class TotpVerify(BaseModel):
    token: str

    @field_validator("token")
    @classmethod
    def token_ok(cls, value):
        value = str(value or "").strip()
        if not re.fullmatch(r"\d{6}", value):
            raise ValueError("Enter the 6-digit code.")
        return value


class SessionInfo(BaseModel):
    id: int
    created_at: str
    expires_at: str


class SessionsResponse(BaseModel):
    sessions: list[SessionInfo]
