output "vpc_id" {
  value = aws_vpc.main.id
}

output "availability_zones" {
  value = local.availability_zones
}

output "public_subnet_ids" {
  value = [aws_subnet.this["public-a"].id, aws_subnet.this["public-b"].id]
}

output "private_app_subnet_id" {
  value = aws_subnet.this["private-app-a"].id
}

output "private_data_subnet_ids" {
  value = [aws_subnet.this["private-data-a"].id, aws_subnet.this["private-data-b"].id]
}

output "alb_security_group_id" {
  value = aws_security_group.alb.id
}

output "k8s_security_group_id" {
  value = aws_security_group.k8s.id
}

output "nat_public_ip" {
  value = aws_instance.nat.public_ip
}

output "nat_private_ip" {
  value = aws_instance.nat.private_ip
}
