from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import main as main_module
from app import services
from app.database import get_db
from app.main import seed_plans


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_pulsea.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    testing_session_local = sessionmaker(
        bind=test_engine,
        autocommit=False,
        autoflush=False,
    )

    # направляем lifespan на изолированную тестовую БД
    monkeypatch.setattr(main_module, "engine", test_engine)
    monkeypatch.setattr(main_module, "SessionLocal", testing_session_local)

    def override_get_db():
        db = testing_session_local()
        try:
            yield db
        finally:
            db.close()

    main_module.app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(main_module.app) as test_client:
            yield test_client
    finally:
        main_module.app.dependency_overrides.clear()
        test_engine.dispose()

# чтобы не было повторов кода
def _create_client(
    client: TestClient,
    name: str = "Иван Петров",
    phone: str = "+79991234567",
) -> dict:
    response = client.post("/clients", json={"name": name, "phone": phone})
    assert response.status_code == 201
    return response.json()


# 4 обязательных теста (по условию задачи)

# повторная регистрация с тем же телефоном возвращает 409
def test_duplicate_phone_returns_409(client: TestClient):
    _create_client(client, name="Иван", phone="+79991234567")

    same_phone = client.post("/clients", json={"name": "Пётр", "phone": "+79991234567"})
    assert same_phone.status_code == 409

    same_phone_other_format = client.post(
        "/clients", json={"name": "Сергей", "phone": "8 (999) 123-45-67"}
    )
    assert same_phone_other_format.status_code == 409

# посещение списывает занятие, а когда занятия закончились, следующее посещение возвращает 400
def test_visit_decrements_and_blocks_when_exhausted(client: TestClient):
    created_client = _create_client(client)
    client_id = created_client["id"]

    # покупаем разовое (1 занятие)
    membership = client.post(f"/clients/{client_id}/memberships", json={"plan_id": 1})
    assert membership.status_code == 201
    assert membership.json()["remaining_visits"] == 1

    # первое посещение списывает единственное занятие
    first_visit = client.post(f"/clients/{client_id}/visits")
    assert first_visit.status_code == 201
    assert first_visit.json()["remaining_visits"] == 0

    # второе посещение отклоняется
    second_visit = client.post(f"/clients/{client_id}/visits")
    assert second_visit.status_code == 400
    assert second_visit.json()["detail"] == "Нет активного абонемента"

    # абонемент больше не активен
    detail = client.get(f"/clients/{client_id}")
    assert detail.status_code == 200
    assert detail.json()["active_membership"] is None

    # дополнительная проверка списания на тарифе "8 занятий"
    second_client = _create_client(client, name="Мария", phone="+79990001122")
    second_id = second_client["id"]
    assert client.post(f"/clients/{second_id}/memberships", json={"plan_id": 2}).status_code == 201
    visit = client.post(f"/clients/{second_id}/visits")
    assert visit.status_code == 201
    assert visit.json()["remaining_visits"] == 7

# у безлимита занятия не списываются
def test_unlimited_membership_does_not_decrement(client: TestClient):
    created_client = _create_client(client)
    client_id = created_client["id"]

    membership = client.post(f"/clients/{client_id}/memberships", json={"plan_id": 3})
    assert membership.status_code == 201
    assert membership.json()["remaining_visits"] is None

    for _ in range(3):
        visit = client.post(f"/clients/{client_id}/visits")
        assert visit.status_code == 201
        assert visit.json()["remaining_visits"] is None

    detail = client.get(f"/clients/{client_id}")
    assert detail.status_code == 200
    assert detail.json()["active_membership"]["remaining_visits"] is None

    history = client.get(f"/clients/{client_id}/visits")
    assert history.status_code == 200
    assert len(history.json()) == 3

# второй активный абонемент купить нельзя: 409
def test_cannot_buy_second_active_membership(client: TestClient):
    created_client = _create_client(client)
    client_id = created_client["id"]

    first = client.post(f"/clients/{client_id}/memberships", json={"plan_id": 2})
    assert first.status_code == 201

    second = client.post(f"/clients/{client_id}/memberships", json={"plan_id": 3})
    assert second.status_code == 409


# Дополнительные проверки краевых случаев

# идемпотентность сидинга
def test_plans_seeded_and_idempotent(client: TestClient):
    response = client.get("/plans")
    assert response.status_code == 200
    assert response.json() == [
        {"id": 1, "name": "Разовое", "visits_limit": 1, "duration_days": 7, "price": 1000},
        {"id": 2, "name": "8 занятий", "visits_limit": 8, "duration_days": 30, "price": 6000},
        {"id": 3, "name": "Безлимит", "visits_limit": None, "duration_days": 30, "price": 9000},
    ]

    with main_module.SessionLocal() as db:
        seed_plans(db)
    assert len(client.get("/plans").json()) == 3

# истекший абонемент
def test_expired_membership_blocks_visit_and_allows_renewal(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    purchase_date = date.today()
    monkeypatch.setattr(services, "get_today", lambda: purchase_date)

    created_client = _create_client(client)
    client_id = created_client["id"]
    assert client.post(f"/clients/{client_id}/memberships", json={"plan_id": 1}).status_code == 201

    # переносимся на день после окончания срока (7 дней действуют включительно)
    monkeypatch.setattr(services, "get_today", lambda: purchase_date + timedelta(days=8))

    assert client.get(f"/clients/{client_id}").json()["active_membership"] is None

    visit = client.post(f"/clients/{client_id}/visits")
    assert visit.status_code == 400
    assert visit.json()["detail"] == "Нет активного абонемента"

    # после истечения срока можно купить новый абонемент
    renewal = client.post(f"/clients/{client_id}/memberships", json={"plan_id": 2})
    assert renewal.status_code == 201

# посещение в последний день
def test_visit_on_last_valid_day_is_allowed(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    purchase_date = date.today()
    monkeypatch.setattr(services, "get_today", lambda: purchase_date)

    created_client = _create_client(client)
    client_id = created_client["id"]
    assert client.post(f"/clients/{client_id}/memberships", json={"plan_id": 1}).status_code == 201

    monkeypatch.setattr(services, "get_today", lambda: purchase_date + timedelta(days=7))
    visit = client.post(f"/clients/{client_id}/visits")
    assert visit.status_code == 201
    assert visit.json()["remaining_visits"] == 0

# порядок истории посещений
def test_visits_history_newest_first(client: TestClient):
    created_client = _create_client(client)
    client_id = created_client["id"]
    client.post(f"/clients/{client_id}/memberships", json={"plan_id": 2})

    visit_ids = [
        client.post(f"/clients/{client_id}/visits").json()["id"]
        for _ in range(3)
    ]

    history = client.get(f"/clients/{client_id}/visits")
    assert history.status_code == 200
    assert [item["id"] for item in history.json()] == list(reversed(visit_ids))

# 404 по всем путям
def test_not_found_404_responses(client: TestClient):
    assert client.get("/clients/999").status_code == 404
    assert client.post("/clients/999/memberships", json={"plan_id": 1}).status_code == 404
    assert client.post("/clients/999/visits").status_code == 404
    assert client.get("/clients/999/visits").status_code == 404

    created_client = _create_client(client)
    client_id = created_client["id"]
    assert client.post(f"/clients/{client_id}/memberships", json={"plan_id": 999}).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "", "phone": "+79991234567"},
        {"name": "   ", "phone": "+79991234567"},
        {"name": "Иван", "phone": "abc"},
        {"name": "Иван", "phone": "12345"},
        {"name": "Иван"},
    ],
)

# параметризированные 422
def test_validation_errors_return_422(client: TestClient, payload: dict):
    response = client.post("/clients", json=payload)
    assert response.status_code == 422

# поиск по телефону
def test_search_client_by_phone_bonus(client: TestClient):
    created_client = _create_client(client, name="Елена", phone="+79995554433")

    found_encoded = client.get("/clients", params={"phone": "+79995554433"})
    assert found_encoded.status_code == 200
    assert len(found_encoded.json()) == 1
    assert found_encoded.json()[0]["id"] == created_client["id"]

    found_alt_format = client.get("/clients", params={"phone": "8 (999) 555-44-33"})
    assert found_alt_format.status_code == 200
    assert found_alt_format.json()[0]["id"] == created_client["id"]

    found_unencoded_plus = client.get("/clients?phone=+79995554433")
    assert found_unencoded_plus.status_code == 200
    assert found_unencoded_plus.json()[0]["id"] == created_client["id"]

    not_found = client.get("/clients", params={"phone": "+79990000000"})
    assert not_found.status_code == 200
    assert not_found.json() == []

    invalid = client.get("/clients", params={"phone": "bad-phone"})
    assert invalid.status_code == 422