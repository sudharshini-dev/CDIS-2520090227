#!/bin/bash
# EC2 launch template "User data". Amazon Linux 2023. Edit REPO_URL and DB_URL.
REPO_URL="https://github.com/YOURUSERNAME/CDIS-HA-DR-AWS.git"
DB_URL="mysql+pymysql://admin:YOUR_DB_PASSWORD@YOUR-RDS-ENDPOINT:3306/appdb"
dnf install -y docker git
systemctl enable --now docker
git clone "$REPO_URL" /opt/app
cd /opt/app/project
docker build -t hadr-app .
docker run -d --restart always -p 80:8080 -e DB_URL="$DB_URL" --name hadr hadr-app
