from datetime import date, datetime, timezone

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

# Время
def utc_now() -> datetime:
    return datetime.now(timezone.utc)

# Тарифы
class Plan(Base):
    __tablename__ = "plans"
    __table_args__ = (
        CheckConstraint("duration_days > 0", name="ck_plans_duration_positive"), # валидация значений
        CheckConstraint("price >= 0", name="ck_plans_price_non_negative"),
        CheckConstraint(
            "visits_limit IS NULL OR visits_limit > 0",
            name="ck_plans_visits_limit_valid",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True) # без autoincrement, потому что стартовые тарифы создаются с фиксированными id (1, 2, 3)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    visits_limit: Mapped[int | None] = mapped_column(Integer, nullable=True) # None для безлимита
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    price: Mapped[int] = mapped_column(Integer, nullable=False)

    memberships: Mapped[list["Membership"]] = relationship(back_populates="plan")

# Клиенты
class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False) # unique=True защищает от дубликатов на уровне БД, index=True ускоряет поиск по телефону
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    # При удалении клиента автоматически удаляются его абонементы и история посещений
    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="client", cascade="all, delete-orphan"
    )
    visits: Mapped[list["Visit"]] = relationship(
        back_populates="client", cascade="all, delete-orphan"
    )

# Абонемент
class Membership(Base):
    # Активность (так как нет флага по типу is_active) вычисляется динамически по end_date >= today и remaining_visits
    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint(
            "remaining_visits IS NULL OR remaining_visits >= 0",
            name="ck_memberships_remaining_non_negative",
        ),
        CheckConstraint("end_date >= start_date", name="ck_memberships_dates_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=False
    )
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("plans.id", ondelete="RESTRICT"), nullable=False # RESTRICT запрещает удалять тариф, пока к нему привязан хотя бы один проданный абонемент
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    remaining_visits: Mapped[int | None] = mapped_column(Integer, nullable=True) # копия лимита из тарифа в момент продажи (изменение тарифа в будущем не сломает старые абонементы)
    created_at: Mapped[datetime] = mapped_column( 
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    client: Mapped["Client"] = relationship(back_populates="memberships")
    plan: Mapped["Plan"] = relationship(back_populates="memberships")
    visits: Mapped[list["Visit"]] = relationship(
        back_populates="membership", cascade="all, delete-orphan"
    )

    @property
    def plan_name(self) -> str:
        return self.plan.name

# Журнал посещений
class Visit(Base):
    __tablename__ = "visits"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # специальная денормализация: client_id хранится рядом с membership_id, чтобы выборка истории посещений клиента шла по индексу без JOIN
    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=False
    )
    membership_id: Mapped[int] = mapped_column(
        ForeignKey("memberships.id", ondelete="CASCADE"), index=True, nullable=False
    )
    visited_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )

    client: Mapped["Client"] = relationship(back_populates="visits")
    membership: Mapped["Membership"] = relationship(back_populates="visits")