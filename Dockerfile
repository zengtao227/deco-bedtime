FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY deco_bedtime/ deco_bedtime/

CMD ["python", "-m", "deco_bedtime.main"]
