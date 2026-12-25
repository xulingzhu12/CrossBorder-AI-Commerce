import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
if os.getenv("DB_HOST"):
    url = URL.create(
        "mysql+pymysql", username=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"], host=os.environ["DB_HOST"],
        port=int(os.getenv("DB_PORT", "3306")), database=os.environ["DB_NAME"],
    )
else:
    url = URL.create("sqlite", database=os.getenv("DEMO_DB", "demo.db"))

engine = create_engine(url, pool_pre_ping=True)
SessionLocal = sessionmaker(autoflush=False, bind=engine)
Base = declarative_base()
