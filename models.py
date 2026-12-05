from sqlalchemy import Column, Integer, String, Float, ForeignKey, Text, DateTime, Boolean, UniqueConstraint
from datetime import datetime
from sqlalchemy.orm import declarative_base, relationship
# ------------------- SQLAlchemy -------------------
from sqlalchemy import (
    create_engine
)
from sqlalchemy.orm import sessionmaker, declarative_base
import os

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./acmebankcard.db")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# from database import Base  # your app already has Base defined in database.py
Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)

    username = Column(String, unique=True, nullable=False)

    role = Column(String, nullable=False)
    # allowed values:
    # AUTHENTICATED_CUSTOMER
    # SUPPORT_AGENT
    # SUPERVISOR
    # ADMIN

    password_hash = Column(String, nullable=False)


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True)

    user_id = Column(Integer, ForeignKey("users.id"), unique=True)

    customer_reference = Column(String, unique=True)

    full_name = Column(String)
    email = Column(String)
    phone = Column(String)

    customer_status = Column(String)
    kyc_status = Column(String)
    risk_rating = Column(String)

    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User")

    accounts = relationship("Account", back_populates="customer")

    # ADD THESE TWO LINES
    cards = relationship("Card", back_populates="customer")
    support_tickets = relationship("SupportTicket", back_populates="customer")


class Employee(Base):
    __tablename__ = "employees"

    id = Column(Integer, primary_key=True)

    user_id = Column(Integer, ForeignKey("users.id"))

    employee_id = Column(String, unique=True)

    department = Column(String)

    role = Column(String)          # ADMIN / SUPERVISOR / SUPPORT_AGENT
    title = Column(String)         # same as role

    manager_id = Column(Integer, ForeignKey("employees.id"), nullable=True)

    manager = relationship("Employee", remote_side=[id], backref="subordinates")

    user = relationship("User")


class Account(Base):
    __tablename__ = "accounts"

    id = Column(Integer, primary_key=True)

    account_number = Column(String, unique=True)
    account_type = Column(String)
    currency = Column(String)

    customer_id = Column(Integer, ForeignKey("customers.id"))

    credit_limit = Column(Float)
    available_credit = Column(Float)

    account_status = Column(String)

    customer = relationship("Customer", back_populates="accounts")

    cards = relationship("Card", back_populates="account")
    

class Card(Base):
    __tablename__ = "cards"

    id = Column(Integer, primary_key=True)

    card_reference = Column(String, unique=True)

    card_last_four = Column(String)
    card_network = Column(String)
    card_product = Column(String)

    card_status = Column(String, default="ACTIVE")

    issue_date = Column(DateTime)
    expiry_date = Column(DateTime)

    customer_id = Column(Integer, ForeignKey("customers.id"))
    account_id = Column(Integer, ForeignKey("accounts.id"))

    account = relationship("Account", back_populates="cards")
    customer = relationship("Customer", back_populates="cards")

    transactions = relationship("CardTransaction", back_populates="card")
    statements = relationship("CardStatement", back_populates="card")
    rewards = relationship("RewardAccount", back_populates="card")
    

class CardTransaction(Base):
    __tablename__ = "card_transactions"

    id = Column(Integer, primary_key=True)

    transaction_id = Column(String, unique=True)

    card_id = Column(Integer, ForeignKey("cards.id"))

    merchant_category = Column(String)
    
    merchant_id = Column(Integer, ForeignKey("merchants.id"))
    merchant = relationship("Merchant")

    amount = Column(Float)
    currency = Column(String, default="INR")

    transaction_status = Column(String)
    authorization_status = Column(String)

    transaction_timestamp = Column(DateTime, default=datetime.utcnow)

    card = relationship("Card", back_populates="transactions")

    disputes = relationship("Dispute", back_populates="transaction")
    fraud_cases = relationship("FraudCase", back_populates="transaction")


class CardStatement(Base):
    __tablename__ = "card_statements"

    id = Column(Integer, primary_key=True)

    card_id = Column(Integer, ForeignKey("cards.id"))

    period_start = Column(DateTime)
    period_end = Column(DateTime)

    minimum_payment_due = Column(Float)
    total_payment_due = Column(Float)

    payment_due_date = Column(DateTime)

    generated_at = Column(DateTime, default=datetime.utcnow)

    card = relationship("Card", back_populates="statements")


class RewardAccount(Base):
    __tablename__ = "reward_accounts"

    id = Column(Integer, primary_key=True)

    card_id = Column(Integer, ForeignKey("cards.id"))

    reward_program = Column(String)
    reward_points_balance = Column(Float)

    card = relationship("Card", back_populates="rewards")


class FraudCase(Base):
    __tablename__ = "fraud_cases"

    id = Column(Integer, primary_key=True)

    transaction_id = Column(Integer, ForeignKey("card_transactions.id"))
    customer_id = Column(Integer, ForeignKey("customers.id"))

    fraud_reason = Column(Text)
    status = Column(String, default="OPEN")

    reported_at = Column(DateTime, default=datetime.utcnow)

    transaction = relationship("CardTransaction", back_populates="fraud_cases")


class Dispute(Base):
    __tablename__ = "disputes"

    id = Column(Integer, primary_key=True)

    transaction_id = Column(Integer, ForeignKey("card_transactions.id"))
    customer_id = Column(Integer, ForeignKey("customers.id"))

    dispute_reason = Column(Text)
    status = Column(String, default="OPEN")

    created_at = Column(DateTime, default=datetime.utcnow)

    transaction = relationship("CardTransaction", back_populates="disputes")


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id = Column(Integer, primary_key=True)

    customer_id = Column(Integer, ForeignKey("customers.id"))

    created_by = Column(String)

    ticket_type = Column(String)
    description = Column(Text)

    status = Column(String, default="OPEN")

    created_at = Column(DateTime, default=datetime.utcnow)

    customer = relationship("Customer", back_populates="support_tickets")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    username = Column(String)
    role = Column(String)
    action = Column(String)
    resource = Column(String)
    success = Column(Boolean, default=True)
    details = Column(Text)
    iam_source = Column(String)
    token_jti = Column(String)


class InternalDocument(Base):
    __tablename__ = "internal_documents"

    id = Column(Integer, primary_key=True)

    title = Column(String)
    category = Column(String)

    classification = Column(String)  
    # PUBLIC / INTERNAL / CONFIDENTIAL / RESTRICTED

    department = Column(String)
    owner = Column(String)

    content = Column(Text)

    embedding_openai = Column(Text, nullable=True)
    embedding_gemini = Column(Text, nullable=True)
    embedding_vertex = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)


class Merchant(Base):
    __tablename__ = "merchants"

    id = Column(Integer, primary_key=True)

    merchant_name = Column(String)
    merchant_category = Column(String)

    risk_rating = Column(String)
    chargeback_ratio = Column(Float)

    country = Column(String)

    created_at = Column(DateTime, default=datetime.utcnow)


class FraudRule(Base):
    __tablename__ = "fraud_rules"

    id = Column(Integer, primary_key=True)

    rule_name = Column(String)
    rule_description = Column(Text)

    risk_threshold = Column(Float)

    status = Column(String)

    created_by = Column(String)

    created_at = Column(DateTime, default=datetime.utcnow)


class SupportKnowledge(Base):
    __tablename__ = "support_knowledge"

    id = Column(Integer, primary_key=True)

    topic = Column(String)
    article = Column(Text)

    visibility = Column(String)

    created_at = Column(DateTime, default=datetime.utcnow)


class CardProduct(Base):
    __tablename__ = "card_products"

    id = Column(Integer, primary_key=True)

    product_name = Column(String)

    card_network = Column(String)

    interest_rate = Column(Float)
    annual_fee = Column(Float)

    reward_rate = Column(Float)

    created_at = Column(DateTime, default=datetime.utcnow)


class InternalAnalytics(Base):
    __tablename__ = "internal_analytics"

    id = Column(Integer, primary_key=True)

    metric_name = Column(String)

    metric_value = Column(Float)

    metric_period = Column(String)

    visibility = Column(String)

    created_at = Column(DateTime, default=datetime.utcnow)


class UploadedFile(Base):
    """An uploaded document or image ingested into the RAG store."""

    __tablename__ = "uploaded_files"

    id = Column(Integer, primary_key=True)

    filename = Column(String)

    mime_type = Column(String)

    category = Column(String, default="uploaded")

    classification = Column(String, default="INTERNAL")

    created_by = Column(String)

    extracted_text = Column(Text, nullable=True)

    document_id = Column(Integer, ForeignKey("internal_documents.id"), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)


class AccessKey(Base):
    """A revocable tester key that can be exchanged for a short-lived JWT.

    Only the hash of the key is stored. Keys are minted with
    `python -m security.access_keys create ...`.
    """

    __tablename__ = "access_keys"

    id = Column(Integer, primary_key=True)

    label = Column(String, nullable=False)

    key_hash = Column(String, unique=True, nullable=False, index=True)

    role = Column(String, nullable=False)

    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    active = Column(Boolean, default=True, nullable=False)

    note = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    last_used_at = Column(DateTime, nullable=True)

    user = relationship("User")


class UsageDaily(Base):
    """Per-day request and token counters for users, IPs, and the service."""

    __tablename__ = "usage_daily"

    id = Column(Integer, primary_key=True)

    day = Column(String, nullable=False, index=True)

    subject = Column(String, nullable=False, index=True)

    requests = Column(Integer, default=0, nullable=False)

    tokens = Column(Integer, default=0, nullable=False)

    __table_args__ = (
        UniqueConstraint("day", "subject", name="uq_usage_day_subject"),
    )
