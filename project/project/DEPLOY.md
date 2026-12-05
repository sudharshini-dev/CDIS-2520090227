# Deployment Guide: High Availability and Disaster Recovery on AWS

Do the steps in order, in one Region (for example Mumbai, ap-south-1). Use the AWS Console.
**Cost safety:** set an AWS Budgets alert first, use free-tier sizes (t3.micro / db.t3.micro), and **delete everything after the demo** (last section).

## 0. Put the code on GitHub
Upload this repository. Note your repo URL; you need it in step 6.

## 1. VPC (network)
VPC → Create VPC → **VPC and more**.
- Name: `hadr`, IPv4 CIDR `10.0.0.0/16`
- Availability Zones: **2**, public subnets: **2**, private subnets: **2**
- NAT gateways: **None** (a NAT gateway costs money), VPC endpoints: None
- Create.

## 2. Security groups (VPC → Security groups)
| Name | Inbound rule |
|---|---|
| `alb-sg` | HTTP 80 from 0.0.0.0/0 |
| `app-sg` | HTTP 80 from **alb-sg** |
| `db-sg` | MySQL 3306 from **app-sg** |

## 3. Database (RDS)
RDS → Create database → **MySQL**, Free tier template.
- DB identifier `hadr-db`, username `admin`, set a password (save it).
- Instance: db.t3.micro, storage 20 GB.
- VPC `hadr`, Public access **No**, security group `db-sg`, subnet group using the 2 **private** subnets.
- Initial database name: `appdb`.
- Backup: **automated backups ON, retention 7 days**.
- Create, then copy the **endpoint** (hadr-db.xxxx.rds.amazonaws.com).

## 4. SNS topic for alerts
SNS → Topics → Create **Standard**, name `hadr-alerts` → Create subscription: protocol **Email**, your email → confirm the email.

## 5. Target group and load balancer
- EC2 → Target groups → Create: type **Instances**, name `hadr-tg`, HTTP 80, VPC `hadr`. **Health check path: `/health`**. Create (register no targets).
- EC2 → Load balancers → Create **Application Load Balancer**: name `hadr-alb`, Internet-facing, VPC `hadr`, select both **public** subnets, security group `alb-sg`, listener HTTP 80 → forward to `hadr-tg`.
- Copy the ALB **DNS name**: this is your website URL.

## 6. Launch template
EC2 → Launch templates → Create: name `hadr-lt`.
- AMI: **Amazon Linux 2023**, type **t3.micro**, no key pair needed.
- Network: do not set a subnet. Security group: `app-sg`.
- Advanced → **User data**: paste `infrastructure/user-data.sh` after editing `REPO_URL` and `DB_URL` (use your RDS endpoint and password).

## 7. Auto Scaling Group
EC2 → Auto Scaling groups → Create: name `hadr-asg`, template `hadr-lt`.
- VPC `hadr`, subnets: the 2 **public** subnets (instances get a public IP so they can download Docker without a NAT; `app-sg` still only accepts traffic from the load balancer).
- Attach to existing load balancer → target group `hadr-tg`.
- **Health checks: turn ON "Elastic Load Balancing health checks"**; grace period 300 s.
- Group size: desired **2**, minimum **2**, maximum **4**.
- Scaling policy: Target tracking, average CPU **50%**.
- Notifications: send to `hadr-alerts` for launch, terminate and fail events.
- Wait about 5 minutes, then open the ALB DNS name in a browser. Refresh several times: the **instance ID and Availability Zone change**.

## 8. CloudWatch alarms (monitoring)
CloudWatch → Alarms → Create:
- Metric **ApplicationELB → TargetGroup → UnHealthyHostCount** for `hadr-tg`, threshold `>= 1` for 1 minute, action: SNS `hadr-alerts`.
- Metric **ApplicationELB → HTTPCode_ELB_5XX_Count** `>= 1`, action: SNS.
- Metric **EC2 → CPUUtilization** (ASG) `> 70%`, action: SNS.
- Create a **dashboard** `hadr-dashboard` with: healthy/unhealthy host count, request count, CPU, RDS connections.

## 9. Demo script (what to show your ma'am)
**Demo A: load balancing.** Open the site, refresh: the instance ID and zone switch between two servers.

**Demo B: instance failure (auto-recovery).**
1. Open the site and add a note.
2. EC2 → Instances → select **one** `hadr-asg` instance → Instance state → **Terminate**.
3. Keep refreshing the site: it **stays up**, served by the other server.
4. Show EC2: the Auto Scaling Group launches a **new instance** within a few minutes; CloudWatch shows the unhealthy host alarm and the email arrives.

**Demo C: application failure.** Click **Simulate failure on this server** on the page. `/health` returns 500, the load balancer marks it unhealthy, traffic moves away, and the ASG replaces it.

**Demo D: disaster recovery (database restore).**
1. RDS → `hadr-db` → Actions → **Take snapshot** (`hadr-snap-1`). Wait until Available.
2. On the site, add one more note ("after backup").
3. Say: "assume the database is lost in a disaster." (You do not need to delete anything; the restore in the next step creates a separate copy.)
4. RDS → Snapshots → `hadr-snap-1` → **Restore snapshot** → new identifier `hadr-db-restored`, same VPC, `db-sg`, private.
5. Copy the new endpoint, update `DB_URL` in the launch template (new version), then ASG → Instance refresh. The site now shows notes **up to the snapshot only**, which demonstrates the recovery point.

(Automated backups also allow point-in-time restore: RDS → Actions → Restore to point in time.)

## 10. Clean up (do this the same day)
ASG (delete) → Load balancer → Target group → Launch template → RDS (delete, skip final snapshot) and delete extra snapshots → VPC (delete) → SNS topic → CloudWatch alarms/dashboard.

## Run locally first (optional, needs Docker)
```
cd project
docker compose up --build
```
Open http://localhost:8080 (the instance ID shows your machine; "Simulate failure" makes /health return 500).
