from datetime import date, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models import Client, Membership, Plan, Visit

# исключения


class AppError(Exception):
    """Базовое доменное исключение приложения."""


class ClientNotFoundError(AppError):
    pass


class PlanNotFoundError(AppError):
    pass


class DuplicatePhoneError(AppError):
    pass


class ActiveMembershipExistsError(AppError):
    pass


class NoActiveMembershipError(AppError):
    pass


# вынесено в отдельную функцию для удобной подмены даты в тестах
def get_today() -> date:
    return date.today()

# все тарифы по id
def list_plans(db: Session) -> list[Plan]:
    stmt = select(Plan).order_by(Plan.id)
    return list(db.scalars(stmt).all())

# создание клиента
def create_client(db: Session, name: str, phone: str) -> Client:
    existing = db.scalars(select(Client).where(Client.phone == phone)).first()
    if existing is not None:
        raise DuplicatePhoneError("Клиент с таким телефоном уже существует")

    client = Client(name=name, phone=phone)
    db.add(client)
    try:
        db.commit()
    except IntegrityError as exc:
        # страховка: два параллельных запроса могли одновременно пройти SELECT выше
        db.rollback()
        raise DuplicatePhoneError("Клиент с таким телефоном уже существует") from exc

    db.refresh(client)
    return client

# поиск клиента по id
def get_client_or_raise(db: Session, client_id: int) -> Client:
    client = db.get(Client, client_id)
    if client is None:
        raise ClientNotFoundError("Клиент не найден")
    return client

# список клиентов
def list_clients(db: Session, phone: str | None = None) -> list[Client]:
    stmt = select(Client).order_by(Client.id)
    if phone is not None:
        stmt = stmt.where(Client.phone == phone)
    return list(db.scalars(stmt).all())

# текущий активный абонемент клиента
def get_active_membership(
    db: Session,
    client_id: int,
    today: date | None = None,
) -> Membership | None:
    current_date = today or get_today()
    stmt = (
        select(Membership)

        .options(joinedload(Membership.plan))
        .where(
            Membership.client_id == client_id,
            Membership.end_date >= current_date,
            or_(
                Membership.remaining_visits.is_(None),
                Membership.remaining_visits > 0,
            ),
        )
        .order_by(Membership.id.desc())
        .limit(1)
    )
    return db.scalars(stmt).first()

# активные абонементы для списка клиентов (одним sql запросом) 
def get_active_memberships_map(
    db: Session,
    client_ids: list[int],
    today: date | None = None,
) -> dict[int, Membership]:
    if not client_ids:
        return {}

    current_date = today or get_today()
    stmt = (
        select(Membership)
        .options(joinedload(Membership.plan))
        .where(
            Membership.client_id.in_(client_ids),
            Membership.end_date >= current_date,
            or_(
                Membership.remaining_visits.is_(None),
                Membership.remaining_visits > 0,
            ),
        )
        .order_by(Membership.id.desc())
    )
    active_map: dict[int, Membership] = {}
    for membership in db.scalars(stmt).all():
        # из-за сортировки id.desc() setdefault сохранит самый свежий абонемент клиента
        active_map.setdefault(membership.client_id, membership)
    return active_map

# продажа абонемента
def sell_membership(
    db: Session,
    client_id: int,
    plan_id: int,
    today: date | None = None,
) -> Membership:
    current_date = today or get_today()
    client = get_client_or_raise(db, client_id)

    plan = db.get(Plan, plan_id)
    if plan is None:
        raise PlanNotFoundError("Тариф не найден")

    # В более серьезном проекте с высокой нагрузкой проверку и вставку следовало бы закрыть блокировкой строки 
    # например SELECT ... FOR UPDATE в Postgres
    # в данном тестовом проекте я пренебрег этим
    if get_active_membership(db, client.id, today=current_date) is not None: # проверка, что у клиента нет активного абонемента
        raise ActiveMembershipExistsError("У клиента уже есть активный абонемент")

    membership = Membership(
        client_id=client.id,
        plan_id=plan.id,
        start_date=current_date,
        end_date=current_date + timedelta(days=plan.duration_days), # Последний день срока считается включительно (start_date <= today <= end_date)
        remaining_visits=plan.visits_limit,
    )
    db.add(membership)
    db.flush()
    membership_id = membership.id
    db.commit()

    return db.scalars(
        select(Membership)
        .options(joinedload(Membership.plan))
        .where(Membership.id == membership_id)
    ).one()

# отметка посещения
def register_visit(
    db: Session,
    client_id: int,
    today: date | None = None,
) -> tuple[Visit, int | None]:
    current_date = today or get_today()
    client = get_client_or_raise(db, client_id)

    membership = get_active_membership(db, client.id, today=current_date)
    if membership is None:
        raise NoActiveMembershipError("Нет активного абонемента")
    
    # ветка для безлимитного абонемента
    if membership.remaining_visits is None: 
        visit = Visit(client_id=client.id, membership_id=membership.id)
        db.add(visit)
        db.commit()
        db.refresh(visit)
        return visit, None

    # лимитный абонемент
    # списание прямо в SQL вместо remaining_visits -= 1 в коде Python
    # два одновременных запроса не смогут списать последнее занятие дважды
    stmt = (
        update(Membership)
        .where(
            Membership.id == membership.id,
            Membership.remaining_visits.is_not(None),
            Membership.remaining_visits > 0,
            Membership.end_date >= current_date,
        )
        .values(remaining_visits=Membership.remaining_visits - 1)
    )
    result = db.execute(stmt, execution_options={"synchronize_session": False})
    if result.rowcount == 0:
        db.rollback()
        raise NoActiveMembershipError("Нет активного абонемента")

    visit = Visit(client_id=client.id, membership_id=membership.id)
    db.add(visit)
    db.commit()
    db.refresh(visit)
    db.refresh(membership)
    return visit, membership.remaining_visits

# история посещений
def get_client_visits(db: Session, client_id: int) -> list[Visit]:
    get_client_or_raise(db, client_id)
    stmt = (
        select(Visit)
        .where(Visit.client_id == client_id)
        # сортировка страхует порядок, если два визита получили одинаковый timestamp
        .order_by(Visit.visited_at.desc(), Visit.id.desc())
    )
    return list(db.scalars(stmt).all())