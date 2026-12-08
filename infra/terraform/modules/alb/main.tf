resource "aws_lb" "this" {
  name                       = substr("${var.project_name}-${var.environment}-alb", 0, 32)
  internal                   = false
  load_balancer_type         = "application"
  subnets                    = var.public_subnet_ids
  security_groups            = [var.alb_security_group_id]
  enable_deletion_protection = var.deletion_protection
  drop_invalid_header_fields = true

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-alb"
  })
}

resource "aws_lb_target_group" "k3s" {
  name        = substr("${var.project_name}-${var.environment}-k3s", 0, 32)
  port        = var.ingress_nodeport
  protocol    = "HTTP"
  target_type = "instance"
  vpc_id      = var.vpc_id

  health_check {
    enabled             = true
    protocol            = "HTTP"
    path                = "/healthz"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = merge(var.common_tags, {
    Name = "${var.project_name}-${var.environment}-k3s-targets"
  })
}

resource "aws_lb_target_group_attachment" "k3s" {
  target_group_arn = aws_lb_target_group.k3s.arn
  target_id        = var.k3s_instance_id
  port             = var.ingress_nodeport
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.this.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.k3s.arn
  }
}

resource "aws_lb_listener" "https" {
  count = var.https_certificate_arn == null || var.https_certificate_arn == "" ? 0 : 1

  load_balancer_arn = aws_lb.this.arn
  port              = 443
  protocol          = "HTTPS"
  certificate_arn   = var.https_certificate_arn
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.k3s.arn
  }
}
