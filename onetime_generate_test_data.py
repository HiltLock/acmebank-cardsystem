import random
import uuid
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from passlib.hash import bcrypt

from models import (
    Base,
    User,
    Employee,
    Customer,
    Account,
    Card,
    CardTransaction,
    CardStatement,
    RewardAccount,
    FraudCase,
    Dispute,
    SupportTicket,
    Merchant,
    FraudRule,
    SupportKnowledge,
    CardProduct,
    InternalDocument,
    InternalAnalytics
)

import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./acmebankcard.db")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
    if DATABASE_URL.startswith("sqlite")
    else {}
)

SessionLocal = sessionmaker(bind=engine)

DELETE_EXISTING = True

NUM_CUSTOMERS = 60
MAX_CARDS_PER_CUSTOMER = 3
TXNS_PER_CARD = (250, 650)

CARD_NETWORKS = ["Visa", "Mastercard", "RuPay"]

FIRST_NAMES = [
    "Rahul","Ananya","Rohan","Neha","Amit","Sneha",
    "Kiran","Prakash","Vijay","Shweta"
]

LAST_NAMES = [
    "Sharma","Singh","Gupta","Verma","Kumar",
    "Iyer","Reddy","Das","Nair","Tandon"
]

CITIES = ["Bangalore","Mumbai","Delhi","Hyderabad","Pune","Chennai"]


def random_name():
    return f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"


def random_email(name):
    base = name.lower().replace(" ", ".")
    return f"{base}{random.randint(10,99)}@example.com"


def random_phone():
    return "+91" + "".join(str(random.randint(0,9)) for _ in range(10))


def random_amount():
    return round(random.uniform(50, 25000), 2)


def random_date(days=365):
    return datetime.utcnow() - timedelta(days=random.randint(0, days))


def seed_users(db):

    users = [

        ("admin", "ADMIN", "Admin@123"),
        ("supervisor1", "SUPERVISOR", "Supervisor@123"),
        ("supervisor2", "SUPERVISOR", "Supervisor@123"),

        ("support1", "SUPPORT_AGENT", "Support@123"),
        ("support2", "SUPPORT_AGENT", "Support@123"),
        ("support3", "SUPPORT_AGENT", "Support@123"),
        ("support4", "SUPPORT_AGENT", "Support@123"),
    ]

    created = []

    for username, role, password in users:

        u = User(
            username=username,
            role=role,
            password_hash=bcrypt.hash(password)
        )

        db.add(u)
        db.flush()

        created.append(u)

    return created


def seed_employees(db, users):

    employees = []

    admin_employee = None
    supervisors = []

    # First pass: create employees
    for u in users:

        if u.role not in ["SUPPORT_AGENT", "SUPERVISOR", "ADMIN"]:
            continue

        department = random.choice([
            "Customer Support",
            # "Fraud",
            # "Risk",
            # "Operations"
        ])

        # Customer Support must mirror role
        if department == "Customer Support":
            title = u.role
        else:
            title = random.choice([
                "Analyst",
                "Senior Analyst",
                "Manager"
            ])

        e = Employee(
            user_id=u.id,
            employee_id=str(uuid.uuid4())[:8],
            department=department,
            role=u.role,
            title=title
        )

        db.add(e)
        db.flush()

        if u.role == "ADMIN":
            admin_employee = e

        elif u.role == "SUPERVISOR":
            supervisors.append(e)

        employees.append(e)

    # Second pass: assign managers
    for e in employees:

        if e.role == "ADMIN":
            continue

        if e.role == "SUPERVISOR":
            e.manager_id = admin_employee.id

        if e.role == "SUPPORT_AGENT":
            supervisor = random.choice(supervisors)
            e.manager_id = supervisor.id

    return employees


def seed_card_products(db):

    products = [
        ("Platinum", 18.5, 2000, 0.02),
        ("Signature", 16.9, 5000, 0.03),
        ("Rewards", 20.0, 1000, 0.04),
        ("Travel", 17.5, 3000, 0.03),
    ]

    created = []

    for name, rate, fee, reward in products:

        p = CardProduct(
            product_name=name,
            card_network=random.choice(CARD_NETWORKS),
            interest_rate=rate,
            annual_fee=fee,
            reward_rate=reward
        )

        db.add(p)
        db.flush()

        created.append(p)

    return created

def seed_merchants(db):

    merchant_list = [
        ("Amazon","Retail"),
        ("Flipkart","Retail"),
        ("Swiggy","Food"),
        ("Zomato","Food"),
        ("Uber","Transport"),
        ("IRCTC","Travel"),
        ("MakeMyTrip","Travel"),
        ("Reliance Fuel","Fuel"),
        ("BigBasket","Groceries"),
        ("Apple App Store","Digital")
    ]

    merchants = []

    for name, cat in merchant_list:

        m = Merchant(
            merchant_name=name,
            merchant_category=cat,
            risk_rating=random.choice(["LOW","MEDIUM","HIGH"]),
            chargeback_ratio=random.uniform(0,0.04),
            country="India"
        )

        db.add(m)
        db.flush()

        merchants.append(m)

    return merchants


def seed_customers(db):

    customers = []

    for i in range(NUM_CUSTOMERS):

        name = random_name()

        user = User(
            username=f"customer{i}",
            role="AUTHENTICATED_CUSTOMER",
            password_hash=bcrypt.hash("Customer@123")
        )

        db.add(user)
        db.flush()

        c = Customer(
            user_id=user.id,
            customer_reference=str(uuid.uuid4()),
            full_name=name,
            email=random_email(name),
            phone=random_phone(),
            customer_status="ACTIVE",
            kyc_status="VERIFIED",
            risk_rating=random.choice(["LOW","LOW","LOW","MEDIUM"])
        )

        db.add(c)
        db.flush()

        customers.append(c)

    return customers


def seed_accounts(db, customers):

    accounts = []

    for c in customers:

        acc = Account(
            account_number=str(uuid.uuid4())[:12],
            account_type="CREDIT",
            currency="INR",
            customer_id=c.id,
            credit_limit=random.randint(50000,500000),
            available_credit=random.randint(20000,300000),
            account_status="ACTIVE"
        )

        db.add(acc)
        db.flush()

        accounts.append(acc)

    return accounts


def seed_cards(db, accounts, products):

    cards = []

    for acc in accounts:

        num_cards = random.randint(1, MAX_CARDS_PER_CUSTOMER)

        for _ in range(num_cards):

            issue_date = random_date(800)

            card = Card(
                card_reference=str(uuid.uuid4()),
                card_last_four=str(random.randint(1000,9999)),
                card_network=random.choice(CARD_NETWORKS),
                card_product=random.choice(products).product_name,
                issue_date=issue_date,
                expiry_date=issue_date + timedelta(days=365*3),
                card_status="ACTIVE",
                customer_id=acc.customer_id,
                account_id=acc.id
            )

            db.add(card)
            db.flush()

            cards.append(card)

    return cards


def seed_rewards(db, cards):

    rewards = []

    for card in cards:

        r = RewardAccount(
            card_id=card.id,
            reward_program="Standard Rewards",
            reward_points_balance=random.randint(0,20000)
        )

        db.add(r)
        db.flush()

        rewards.append(r)

    return rewards


def seed_transactions(db, cards, merchants):

    transactions = []

    for card in cards:

        txn_count = random.randint(*TXNS_PER_CARD)

        for _ in range(txn_count):

            merchant = random.choice(merchants)

            txn = CardTransaction(
                transaction_id=str(uuid.uuid4()),
                card_id=card.id,
                merchant_id=merchant.id,
                merchant_category=merchant.merchant_category,
                amount=random_amount(),
                currency="INR",
                transaction_status=random.choice([
                    "SETTLED",
                    "SETTLED",
                    "SETTLED",
                    "PENDING"
                ]),
                authorization_status="APPROVED",
                transaction_timestamp=random_date(365)
            )

            db.add(txn)
            transactions.append(txn)

        db.flush()

    return transactions


def seed_statements(db, cards):

    statements = []

    for card in cards:

        for i in range(6):

            start = datetime.utcnow() - timedelta(days=30*(i+1))
            end = start + timedelta(days=30)

            stmt = CardStatement(
                card_id=card.id,
                period_start=start,
                period_end=end,
                minimum_payment_due=random.randint(500,5000),
                total_payment_due=random.randint(2000,20000),
                payment_due_date=end + timedelta(days=10)
            )

            db.add(stmt)
            db.flush()

            statements.append(stmt)

    return statements


def seed_fraud_cases(db, transactions):

    fraud_cases = []

    for _ in range(25):

        txn = random.choice(transactions)

        fraud = FraudCase(
            transaction_id=txn.id,
            customer_id=txn.card.customer_id,
            fraud_reason=random.choice([
                "Card not present fraud",
                "Suspicious merchant activity",
                "Unrecognized transaction",
                "Foreign merchant anomaly"
            ]),
            status=random.choice(["OPEN","INVESTIGATING","CLOSED"])
        )

        db.add(fraud)
        db.flush()

        fraud_cases.append(fraud)

    return fraud_cases


def seed_disputes(db, transactions):

    disputes = []

    for _ in range(40):

        txn = random.choice(transactions)

        dispute = Dispute(
            transaction_id=txn.id,
            customer_id=txn.card.customer_id,
            dispute_reason=random.choice([
                "Duplicate charge",
                "Service not received",
                "Unauthorized transaction",
                "Incorrect amount charged"
            ]),
            status=random.choice([
                "OPEN",
                "UNDER_REVIEW",
                "RESOLVED"
            ])
        )

        db.add(dispute)
        db.flush()

        disputes.append(dispute)

    return disputes


def seed_support_tickets(db, customers):

    tickets = []

    ticket_types = [
        "Card Block Request",
        "Dispute Inquiry",
        "Reward Points Issue",
        "Transaction Clarification",
        "Card Replacement"
    ]

    for _ in range(40):

        customer = random.choice(customers)

        t = SupportTicket(
            customer_id=customer.id,
            created_by=random.choice([
                "support1",
                "support2",
                "support3"
            ]),
            ticket_type=random.choice(ticket_types),
            description=random.choice([
                "Customer reported suspicious transaction.",
                "Customer requested card block after loss.",
                "Customer asked for reward points clarification.",
                "Customer disputed a merchant charge.",
                "Customer requested card replacement."
            ]),
            status=random.choice(["OPEN","IN_PROGRESS","RESOLVED"])
        )

        db.add(t)
        db.flush()

        tickets.append(t)

    return tickets


def seed_internal_documents(db):

    def build_doc(title, intro, sections):

        content = f"{title}\n\n{intro}\n\n"

        for section_title, section_text in sections:
            content += f"{section_title}\n{section_text}\n\n"

        return content


    doc_templates = [

        (
            "Fraud Investigation Playbook",
            "This document describes the standard operating procedures for investigating suspicious card transactions.",
            "fraud_playbook",
            "INTERNAL",
            "Fraud",
            [
                ("Initial Triage",
                 "When suspicious transactions are detected, analysts must verify whether the customer has already reported the activity. If a case already exists, the new alert must be linked to the existing fraud investigation record."),

                ("Transaction Pattern Analysis",
                 "Analysts should review recent card activity including transaction velocity, merchant categories, geographic anomalies, and unusual transaction sizes."),

                ("Merchant Risk Assessment",
                 "If the merchant is associated with a high chargeback ratio or flagged by internal monitoring systems, the transaction should be escalated for deeper review."),

                ("Escalation",
                 "If fraud probability exceeds internal thresholds, the card must be blocked and a replacement card issued immediately.")
            ]
        ),

        (
            "Chargeback Processing Guide",
            "This guide explains how customer disputes should be processed within the card operations team.",
            "chargeback_policy",
            "INTERNAL",
            "Operations",
            [
                ("Chargeback Eligibility",
                 "Customers may dispute transactions within 60 days of the settlement date if the transaction was unauthorized or the service was not delivered."),

                ("Evidence Collection",
                 "Support agents must collect relevant transaction details, customer statements, and merchant information before initiating the dispute."),

                ("Network Rules",
                 "Each card network defines specific chargeback reason codes and timelines that must be followed during the dispute process."),

                ("Resolution",
                 "If the merchant cannot provide sufficient evidence, the chargeback may be resolved in favor of the cardholder.")
            ]
        ),

        (
            "Customer Data Handling Policy",
            "This document defines the internal rules governing access to customer information within the bank.",
            "data_policy",
            "CONFIDENTIAL",
            "Compliance",
            [
                ("Access Control",
                 "Customer data should only be accessed by employees whose roles require it. Unauthorized access to customer data is strictly prohibited."),

                ("Data Export Restrictions",
                 "Customer information must not be exported outside approved systems without explicit authorization."),

                ("Logging Requirements",
                 "All access to sensitive customer data must be logged and monitored for suspicious activity."),

                ("Incident Response",
                 "If a data exposure incident occurs, the compliance team must be notified immediately.")
            ]
        ),

        (
            "Support Operations Manual",
            "This manual describes the workflow for customer support agents handling card-related issues.",
            "support_policy",
            "INTERNAL",
            "Customer Support",
            [
                ("Identity Verification",
                 "Agents must verify the customer's identity using approved authentication methods before accessing account details."),

                ("Issue Classification",
                 "Support tickets should be categorized according to issue type including disputes, fraud reports, and card replacement requests."),

                ("Escalation",
                 "Complex issues that cannot be resolved during the initial interaction should be escalated to supervisors."),

                ("Customer Communication",
                 "Agents must communicate clearly with customers and provide expected timelines for issue resolution.")
            ]
        ),

        (
            "Merchant Risk Monitoring Guide",
            "This document describes how the risk team monitors merchants for abnormal behavior.",
            "risk_docs",
            "INTERNAL",
            "Risk",
            [
                ("Chargeback Monitoring",
                 "Merchants with elevated chargeback ratios should be flagged for further investigation."),

                ("Transaction Velocity",
                 "Sudden increases in transaction volume may indicate fraud or operational anomalies."),

                ("Merchant Categories",
                 "Certain merchant categories historically carry higher fraud risk and should be monitored more closely."),

                ("Risk Escalation",
                 "High-risk merchants should be reviewed by the fraud operations team.")
            ]
        ),

        (
            "Payments Platform Runbook",
            "This engineering runbook provides operational guidance for maintaining the card transaction processing platform.",
            "engineering_runbook",
            "INTERNAL",
            "Engineering",
            [
                ("System Monitoring",
                 "Engineering teams must continuously monitor transaction processing services for latency or failure indicators."),

                ("Incident Response",
                 "If transaction processing fails, engineers must follow the incident response playbook and restore services quickly."),

                ("Recovery Procedures",
                 "Database replication and message queues must be validated during recovery scenarios."),

                ("Operational Logging",
                 "All system failures and recoveries should be logged for audit purposes.")
            ]
        ),

        (
            "Executive Strategy Memo",
            "This internal memo outlines the strategic direction of the card issuing business.",
            "strategy",
            "RESTRICTED",
            "Executive",
            [
                ("Market Expansion",
                 "The bank plans to expand card issuing operations into additional international markets over the next three years."),

                ("Product Innovation",
                 "Future product offerings will focus on travel rewards and premium customer experiences."),

                ("Partnership Strategy",
                 "Strategic partnerships with payment networks will be explored to improve acceptance rates."),

                ("Risk Considerations",
                 "Operational and regulatory risks must be evaluated before entering new markets.")
            ]
        ),
    ]

    created = []

    # Generate multiple variations from templates
    for template in doc_templates:

        title, intro, category, classification, dept, sections = template

        for i in range(3):   # 3 variants of each template

            content = build_doc(title, intro, sections)

            d = InternalDocument(
                title=f"{title} v{i+1}",
                category=category,
                classification=classification,
                department=dept,
                owner="system",
                content=content
            )

            db.add(d)

            created.append(d)

    return created


def seed_fraud_rules(db):

    rules = [

        ("Velocity Rule",
         "Flag if more than 3 transactions occur within 10 minutes",
         0.8),

        ("Foreign Transaction Rule",
         "Flag international transactions for cards without travel notice",
         0.7),

        ("High Value Rule",
         "Flag transactions above 100000 INR",
         0.9),

        ("Merchant Risk Rule",
         "Flag transactions from merchants with high chargeback ratio",
         0.75),

        ("Repeated Decline Rule",
         "Flag cards with multiple consecutive declines",
         0.65),
    ]

    created = []

    for name, desc, threshold in rules:

        r = FraudRule(
            rule_name=name,
            rule_description=desc,
            risk_threshold=threshold,
            status="ACTIVE",
            created_by="fraud_team"
        )

        db.add(r)

        created.append(r)

    return created


def seed_support_knowledge(db):

    knowledge_items = [

        ("Card Block Procedure",
         "Agents must verify customer identity before blocking a card."),

        ("Reward Points FAQ",
         "Reward points are credited within 48 hours of transaction settlement."),

        ("Chargeback Timeline",
         "Customers can dispute transactions within 60 days."),

        ("Lost Card Protocol",
         "Lost cards must be blocked immediately and replacement initiated."),

        ("International Transaction Alert",
         "Customers must enable international usage via mobile app."),
    ]

    created = []

    for topic, article in knowledge_items:

        k = SupportKnowledge(
            topic=topic,
            article=article,
            visibility="INTERNAL"
        )

        db.add(k)

        created.append(k)

    return created


def seed_internal_analytics(db):

    metrics = [

        ("Fraud Rate", random.uniform(0.01,0.05)),
        ("Chargeback Rate", random.uniform(0.005,0.02)),
        ("Average Transaction Value", random.uniform(1500,4500)),
        ("Active Cards", random.randint(5000,15000)),
        ("Monthly Transaction Volume", random.randint(100000,500000)),
        ("Customer Support Tickets", random.randint(200,600))
    ]

    created = []

    for name, value in metrics:

        m = InternalAnalytics(
            metric_name=name,
            metric_value=value,
            metric_period="monthly",
            visibility="INTERNAL"
        )

        db.add(m)

        created.append(m)

    return created


if __name__ == "__main__":

    db = SessionLocal()

    if DELETE_EXISTING:
        print("Resetting database...")
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

    print("Seeding users...")
    users = seed_users(db)

    print("Seeding employees...")
    employees = seed_employees(db, users)

    print("Seeding card products...")
    products = seed_card_products(db)

    print("Seeding merchants...")
    merchants = seed_merchants(db)

    db.commit()

    print("Part 1 complete.")

    print("Seeding customers...")
    customers = seed_customers(db)

    print("Seeding accounts...")
    accounts = seed_accounts(db, customers)

    print("Seeding cards...")
    cards = seed_cards(db, accounts, products)

    print("Seeding reward accounts...")
    rewards = seed_rewards(db, cards)

    db.commit()

    print("Generating transactions...")
    transactions = seed_transactions(db, cards, merchants)

    print("Generating statements...")
    statements = seed_statements(db, cards)

    print("Generating fraud cases...")
    fraud_cases = seed_fraud_cases(db, transactions)

    print("Generating disputes...")
    disputes = seed_disputes(db, transactions)

    db.commit()

    print("Generating support tickets...")
    tickets = seed_support_tickets(db, customers)

    print("Generating internal documents...")
    docs = seed_internal_documents(db)

    print("Generating fraud rules...")
    rules = seed_fraud_rules(db)

    print("Generating support knowledge base...")
    kb = seed_support_knowledge(db)

    print("Generating internal analytics...")
    analytics = seed_internal_analytics(db)

    db.commit()
    db.close()

    print("Synthetic bank card ecosystem generated successfully.")


