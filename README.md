# Check Engine Backend (Django + DRF)

Бекенд для сервісу аналізу електронних чеків:
- Upload фото чеку (JPG/PNG) → OCR → парсинг → збереження
- GET чек за ID
- PATCH чек за ID (nested: можна апдейтити шапку + items + видаляти items)
- GET список чеків
- GET analytics (витрати за період)
- POST export → Excel (.xlsx)
- Swagger docs

## 1) Запуск (dev)

```bash
py -m venv venv
# Windows: venv\Scripts\activate
# Linux/Mac: source venv/bin/activate

pip install -r requirements.txt
py manage.py migrate
py manage.py createsuperuser
py manage.py runserver
```

Swagger:
- http://127.0.0.1:8000/api/docs/

## 2) OCR (Tesseract)

За замовчуванням OCR_PROVIDER=tesseract.
Потрібно встановити системний Tesseract і мови (ukr/eng/rus).

Якщо хочеш без OCR (тільки структура API) — запусти зі stub:
```bash
set OCR_PROVIDER=stub
# або на Linux/Mac:
# export OCR_PROVIDER=stub
```

## 3) API

- POST `/api/receipt/upload` (multipart/form-data, file=jpg/png)
- GET `/api/receipt/{id}`
- PATCH `/api/receipt/{id}`

  Приклад nested PATCH:
  ```json
  {
    "store_name": "АТБ",
    "items": [
      { "id": 10, "name_raw": "Хліб", "quantity": "1.000", "unit_price": "25.00", "position": 1 },
      { "name_raw": "Молоко", "quantity": "2.000", "unit_price": "34.50", "position": 2 }
    ],
    "deleted_item_ids": [12]
  }
  ```

- GET `/api/receipts?store=...&date_from=YYYY-MM-DD&date_to=YYYY-MM-DD&min_total=...&max_total=...`
- GET `/api/analytics?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD`
- POST `/api/receipt/export` JSON: `{"receipt_ids":[1,2,3]}` або `{"receipt_id": 1}`

## 4) Перехід на PostgreSQL (опційно)

Через env vars:
- DJANGO_DB_ENGINE=django.db.backends.postgresql
- DJANGO_DB_NAME=check_engine
- DJANGO_DB_USER=postgres
- DJANGO_DB_PASSWORD=postgres
- DJANGO_DB_HOST=localhost
- DJANGO_DB_PORT=5432

## 2.1 Налаштування мов Tesseract

За замовчуванням `TESSERACT_LANG=ron+eng` (під румунські чеки типу LIDL). Якщо в тебе не встановлені traineddata — постав `TESSERACT_LANG=eng`.
