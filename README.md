# 🔥 FireCast – Algerian Forest Fire FWI Predictor (Flask)

## Run locally
```bash
pip install -r requirements.txt
python application.py            # http://localhost:5000
# production-style:
gunicorn application:application --bind 0.0.0.0:8000
```

## Project layout
```
application.py        Flask app (object is called `application` – required by Elastic Beanstalk)
templates/index.html  UI
static/css, static/js styles + front-end logic
models/sc.pkl         StandardScaler
data/ridge.pkl        Ridge model
Procfile, Dockerfile, .ebextensions/   AWS deployment
```

## Deploy on AWS

### Option 1 – Elastic Beanstalk (easiest)
```bash
pip install awsebcli
eb init -p python-3.12 firecast --region ap-south-1
eb create firecast-env
eb open
```
(Run from the project folder. Health check path `/health` is already configured.)

### Option 2 – EC2
```bash
sudo apt update && sudo apt install -y python3-pip python3-venv nginx
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
gunicorn application:application --bind 127.0.0.1:8000 --workers 2   # put behind nginx / systemd
```
Open port 80 (and 443) in the Security Group.

### Option 3 – Docker (ECS / App Runner / EC2)
```bash
docker build -t firecast .
docker run -p 8000:8000 firecast
```
Push the image to ECR, then run it on App Runner or ECS Fargate (container port 8000, health check `/health`).

> Keep `scikit-learn==1.6.1` – the pickles were created with that version.
