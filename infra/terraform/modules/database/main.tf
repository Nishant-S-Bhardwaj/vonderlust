resource "aws_security_group" "rds" {
  name        = "${var.project_name}-${var.environment}-rds"
  description = "Private database access from the K3s node only."
  vpc_id      = var.vpc_id
  egress      = []

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-rds-sg"
  })
}

resource "aws_vpc_security_group_ingress_rule" "from_k3s" {
  security_group_id            = aws_security_group.rds.id
  referenced_security_group_id = var.k8s_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = var.port
  to_port                      = var.port
  description                  = "Database connections from the K3s node only."
}

resource "aws_db_subnet_group" "this" {
  name       = "${var.project_name}-${var.environment}-db"
  subnet_ids = var.private_data_subnet_ids

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-db-subnets"
  })
}

resource "aws_db_parameter_group" "this" {
  name        = "${var.project_name}-${var.environment}-db-parameters"
  family      = var.parameter_group_family
  description = "Parameter group for ${var.project_name} ${var.environment}."

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-db-parameters"
  })
}

resource "aws_db_instance" "this" {
  identifier                   = "${var.project_name}-${var.environment}-db"
  engine                       = var.engine
  engine_version               = var.snapshot_identifier == null ? var.engine_major_version : null
  instance_class               = var.instance_class
  db_name                      = var.snapshot_identifier == null ? var.db_name : null
  username                     = var.snapshot_identifier == null ? var.username : null
  password                     = var.snapshot_identifier == null ? var.password : null
  snapshot_identifier          = var.snapshot_identifier
  port                         = var.port
  availability_zone            = var.snapshot_identifier == null ? var.primary_availability_zone : null
  db_subnet_group_name         = aws_db_subnet_group.this.name
  parameter_group_name         = aws_db_parameter_group.this.name
  vpc_security_group_ids       = [aws_security_group.rds.id]
  allocated_storage            = var.allocated_storage
  max_allocated_storage        = 0
  storage_type                 = "gp3"
  storage_encrypted            = true
  multi_az                     = false
  publicly_accessible          = false
  backup_retention_period      = 1
  performance_insights_enabled = false
  monitoring_interval          = 0
  auto_minor_version_upgrade   = true
  deletion_protection          = var.deletion_protection
  skip_final_snapshot          = var.skip_final_snapshot
  apply_immediately            = false

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-db"
    Tier = "data"
  })
}
