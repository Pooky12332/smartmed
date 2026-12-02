from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

SQLALCHEMY_DATABASE_URL = "sqlite:///./readings.db"
# Same database file, opened with the async SQLite driver
ASYNC_SQLALCHEMY_DATABASE_URL = "sqlite+aiosqlite:///./readings.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread":False}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

## Async database ##
# Used by the web routes so they can await the database instead of blocking
async_engine = create_async_engine(
    ASYNC_SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread":False}
)

AsyncSessionLocal = async_sessionmaker(
    async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

class Base(DeclarativeBase):
    pass

def get_db():
    with SessionLocal() as db:
        yield db

async def get_async_db():
    async with AsyncSessionLocal() as db:
        yield db
