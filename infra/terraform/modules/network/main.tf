data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  availability_zones = slice(data.aws_availability_zones.available.names, 0, 2)

  subnets = {
    public-a = {
      cidr = "10.0.1.0/24"
      az   = local.availability_zones[0]
      tier = "public"
    }
    public-b = {
      cidr = "10.0.2.0/24"
      az   = local.availability_zones[1]
      tier = "public"
    }
    private-app-a = {
      cidr = "10.0.3.0/24"
      az   = local.availability_zones[0]
      tier = "private-app"
    }
    private-data-a = {
      cidr = "10.0.4.0/24"
      az   = local.availability_zones[0]
      tier = "private-data"
    }
    private-data-b = {
      cidr = "10.0.5.0/24"
      az   = local.availability_zones[1]
      tier = "private-data"
    }
  }

  private_subnet_cidrs = [
    local.subnets["private-app-a"].cidr,
    local.subnets["private-data-a"].cidr,
    local.subnets["private-data-b"].cidr,
  ]
}

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-vpc"
  })
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-igw"
  })
}

resource "aws_subnet" "this" {
  for_each = local.subnets

  vpc_id                  = aws_vpc.main.id
  cidr_block              = each.value.cidr
  availability_zone       = each.value.az
  map_public_ip_on_launch = each.value.tier == "public"

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-${each.key}"
    Tier = each.value.tier
  })
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-public-rt"
  })
}

resource "aws_route" "public_internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.main.id
}

resource "aws_route_table_association" "public" {
  for_each = toset(["public-a", "public-b"])

  subnet_id      = aws_subnet.this[each.key].id
  route_table_id = aws_route_table.public.id
}

resource "aws_route_table" "private_app" {
  vpc_id = aws_vpc.main.id

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-private-app-rt"
  })
}

resource "aws_route_table" "private_data" {
  vpc_id = aws_vpc.main.id

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-private-data-rt"
  })
}

resource "aws_route_table_association" "private_app" {
  subnet_id      = aws_subnet.this["private-app-a"].id
  route_table_id = aws_route_table.private_app.id
}

resource "aws_route_table_association" "private_data" {
  for_each = toset(["private-data-a", "private-data-b"])

  subnet_id      = aws_subnet.this[each.key].id
  route_table_id = aws_route_table.private_data.id
}

resource "aws_security_group" "alb" {
  name        = "${var.project_name}-${var.environment}-alb"
  description = "Public HTTP/S access to the application load balancer."
  vpc_id      = aws_vpc.main.id
  egress      = []

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-alb-sg"
  })
}

resource "aws_security_group" "nat" {
  name        = "${var.project_name}-${var.environment}-nat"
  description = "NAT instance forwarding for private subnets."
  vpc_id      = aws_vpc.main.id
  egress      = []

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-nat-sg"
  })
}

resource "aws_security_group" "k8s" {
  name        = "${var.project_name}-${var.environment}-k3s"
  description = "K3s ingress and node egress."
  vpc_id      = aws_vpc.main.id
  egress      = []

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-k3s-sg"
  })
}

resource "aws_vpc_security_group_ingress_rule" "alb_http" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  description       = "HTTP from the internet."
}

resource "aws_vpc_security_group_ingress_rule" "alb_https" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  description       = "HTTPS from the internet."
}

resource "aws_vpc_security_group_egress_rule" "alb_to_k8s" {
  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = aws_security_group.k8s.id
  ip_protocol                  = "tcp"
  from_port                    = var.ingress_nodeport
  to_port                      = var.ingress_nodeport
  description                  = "ALB traffic to the Kubernetes ingress NodePort."
}

resource "aws_vpc_security_group_ingress_rule" "k8s_from_alb" {
  security_group_id            = aws_security_group.k8s.id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = var.ingress_nodeport
  to_port                      = var.ingress_nodeport
  description                  = "Ingress traffic from the ALB only."
}

resource "aws_vpc_security_group_ingress_rule" "k8s_self" {
  security_group_id            = aws_security_group.k8s.id
  referenced_security_group_id = aws_security_group.k8s.id
  ip_protocol                  = "-1"
  description                  = "Intra-node Kubernetes traffic."
}

resource "aws_vpc_security_group_egress_rule" "k8s_internet" {
  security_group_id = aws_security_group.k8s.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
  description       = "Outbound traffic through the private route table and NAT instance."
}

resource "aws_vpc_security_group_ingress_rule" "nat_private" {
  for_each = {
    for index, cidr in local.private_subnet_cidrs : tostring(index) => cidr
  }

  security_group_id = aws_security_group.nat.id
  cidr_ipv4         = each.value
  ip_protocol       = "-1"
  description       = "Forwarded requests from ${each.value}."
}

resource "aws_vpc_security_group_egress_rule" "nat_egress" {
  for_each = {
    http = {
      protocol = "tcp"
      port     = 80
    }
    https = {
      protocol = "tcp"
      port     = 443
    }
    dns_tcp = {
      protocol = "tcp"
      port     = 53
    }
    dns_udp = {
      protocol = "udp"
      port     = 53
    }
    ntp = {
      protocol = "udp"
      port     = 123
    }
  }

  security_group_id = aws_security_group.nat.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = each.value.protocol
  from_port         = each.value.port
  to_port           = each.value.port
  description       = "NAT egress ${each.key}."
}

resource "aws_instance" "nat" {
  ami                         = var.ami_id
  instance_type               = var.nat_instance_type
  subnet_id                   = aws_subnet.this["public-a"].id
  vpc_security_group_ids      = [aws_security_group.nat.id]
  associate_public_ip_address = true
  source_dest_check           = false

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = 8
    encrypted             = true
    delete_on_termination = true
  }

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-nat"
    Tier = "public"
  })

  depends_on = [
    aws_route.public_internet,
    aws_route_table_association.public,
  ]
}

resource "aws_route" "private_app_default" {
  route_table_id         = aws_route_table.private_app.id
  destination_cidr_block = "0.0.0.0/0"
  network_interface_id   = aws_instance.nat.primary_network_interface_id
}

resource "aws_route" "private_data_default" {
  route_table_id         = aws_route_table.private_data.id
  destination_cidr_block = "0.0.0.0/0"
  network_interface_id   = aws_instance.nat.primary_network_interface_id
}
