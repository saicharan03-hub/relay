"""python -m app.seed  ->  creates demo@relay.dev / demo-pass-123 (a convenience for demos)."""
from sqlalchemy import select

from .config import Settings
from .db import Base, make_engine, make_session_factory
from .models import User
from .security import hash_password

if __name__ == "__main__":
    s = Settings.from_env()
    engine = make_engine(s.database_url)
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as db:
        if not db.execute(select(User).where(User.email == "demo@relay.dev")).scalar():
            db.add(User(email="demo@relay.dev", password_hash=hash_password("demo-pass-123")))
            db.commit()
            print("created demo@relay.dev / demo-pass-123")
        else:
            print("demo user already exists")
