FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt requirements-render.txt ./
RUN pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cpu
RUN pip install -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]