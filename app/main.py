from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import Session

from app import services
from app.database import Base, SessionLocal, engine, get_db
from app.models import Plan
from app.schemas import (
    ClientCreate,
    ClientDetailRead,
    ClientRead,
    MembershipCreate,
    MembershipRead,
    PlanRead,
    VisitCreateResponse,
    VisitRead,
    normalize_phone,
)

# дефолт тарифы
DEFAULT_PLANS = (
    {"id": 1, "name": "Разовое", "visits_limit": 1, "duration_days": 7, "price": 1000},
    {"id": 2, "name": "8 занятий", "visits_limit": 8, "duration_days": 30, "price": 6000},
    {"id": 3, "name": "Безлимит", "visits_limit": None, "duration_days": 30, "price": 9000},
)

# идемпотентно создаёт стартовые тарифы
def seed_plans(db: Session) -> None:
    created = False
    for plan_data in DEFAULT_PLANS:
        if db.get(Plan, plan_data["id"]) is None:
            db.add(Plan(**plan_data))
            created = True
    if created:
        db.commit()

# вместо @app.on_event
@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_plans(db)
    yield


app = FastAPI(
    title="Pulsea Memberships API",
    version="1.0.0",
    description="Backend API для учёта клиентов, абонементов и посещений фитнес-клуба.",
    lifespan=lifespan,
)

# фильтрация полей ответа и автоматическая постройка схемы в SwaggerUI
@app.get("/plans", response_model=list[PlanRead], tags=["Plans"])
def get_plans(db: Session = Depends(get_db)):
    return services.list_plans(db)


@app.post(
    "/clients",
    response_model=ClientRead,
    status_code=status.HTTP_201_CREATED,
    tags=["Clients"],
)
def create_client(payload: ClientCreate, db: Session = Depends(get_db)):
    try:
        return services.create_client(db, name=payload.name, phone=payload.phone)
    except services.DuplicatePhoneError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@app.get("/clients", response_model=list[ClientDetailRead], tags=["Clients"])
def get_clients(
    phone: str | None = Query(default=None, description="Поиск клиента по номеру телефона"),
    db: Session = Depends(get_db),
):
    normalized_phone: str | None = None
    if phone is not None:
        try:
            normalized_phone = normalize_phone(phone)
        except ValueError as exc:
            raise RequestValidationError(
                [
                    {
                        "type": "value_error",
                        "loc": ("query", "phone"),
                        "msg": str(exc),
                        "input": phone,
                    }
                ]
            ) from exc

    clients = services.list_clients(db, phone=normalized_phone)
    active_map = services.get_active_memberships_map(db, [client.id for client in clients])
    return [
        ClientDetailRead(
            id=client.id,
            name=client.name,
            phone=client.phone,
            created_at=client.created_at,
            active_membership=(
                MembershipRead.model_validate(active_map[client.id])
                if client.id in active_map
                else None
            ),
        )
        for client in clients
    ]


@app.get("/clients/{client_id}", response_model=ClientDetailRead, tags=["Clients"])
def get_client(client_id: int, db: Session = Depends(get_db)):
    try:
        client = services.get_client_or_raise(db, client_id)
    except services.ClientNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    active_membership = services.get_active_membership(db, client.id)
    return ClientDetailRead(
        id=client.id,
        name=client.name,
        phone=client.phone,
        created_at=client.created_at,
        active_membership=(
            MembershipRead.model_validate(active_membership)
            if active_membership is not None
            else None
        ),
    )


@app.post(
    "/clients/{client_id}/memberships",
    response_model=MembershipRead,
    status_code=status.HTTP_201_CREATED,
    tags=["Memberships"],
)
def buy_membership(
    client_id: int,
    payload: MembershipCreate,
    db: Session = Depends(get_db),
):
    try:
        return services.sell_membership(db, client_id=client_id, plan_id=payload.plan_id)
    except (services.ClientNotFoundError, services.PlanNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except services.ActiveMembershipExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@app.post(
    "/clients/{client_id}/visits",
    response_model=VisitCreateResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Visits"],
)
def create_visit(client_id: int, db: Session = Depends(get_db)):
    try:
        visit, remaining_visits = services.register_visit(db, client_id=client_id)
    except services.ClientNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except services.NoActiveMembershipError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return VisitCreateResponse(
        id=visit.id,
        client_id=visit.client_id,
        membership_id=visit.membership_id,
        visited_at=visit.visited_at,
        remaining_visits=remaining_visits,
    )


@app.get("/clients/{client_id}/visits", response_model=list[VisitRead], tags=["Visits"])
def get_visits(client_id: int, db: Session = Depends(get_db)):
    try:
        return services.get_client_visits(db, client_id=client_id)
    except services.ClientNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc