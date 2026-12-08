output "vpc_id" {
  description = "VPC identifier."
  value       = module.network.vpc_id
}

output "public_subnet_ids" {
  description = "Public subnet IDs across the two selected availability zones."
  value       = module.network.public_subnet_ids
}

output "private_app_subnet_id" {
  description = "Private application subnet containing the K3s node."
  value       = module.network.private_app_subnet_id
}

output "private_data_subnet_ids" {
  description = "Private data subnet IDs used by RDS."
  value       = module.network.private_data_subnet_ids
}

output "alb_dns_name" {
  description = "Public DNS name of the Application Load Balancer."
  value       = module.alb.dns_name
}

output "media_bucket_name" {
  description = "Private S3 bucket used for application media."
  value       = aws_s3_bucket.media.id
}

output "media_bucket_arn" {
  description = "ARN of the private S3 media bucket."
  value       = aws_s3_bucket.media.arn
}

output "media_bucket_region" {
  description = "AWS region containing the private S3 media bucket."
  value       = var.aws_region
}

output "media_iam_policy_name" {
  description = "Name of the inline S3 media policy attached to the K3s role."
  value       = module.compute.media_iam_policy_name
}

output "nat_instance_public_ip" {
  description = "Public IP address assigned to the NAT instance."
  value       = module.network.nat_public_ip
}

output "nat_instance_private_ip" {
  description = "Private IP address assigned to the NAT instance."
  value       = module.network.nat_private_ip
}

output "k3s_private_ip" {
  description = "Private IP address of the K3s node."
  value       = module.compute.private_ip
}

output "rds_endpoint" {
  description = "RDS address and port."
  value       = module.database.endpoint
}

output "rds_port" {
  description = "RDS listener port."
  value       = module.database.port
}

output "k3s_instance_id" {
  description = "K3s EC2 instance ID."
  value       = module.compute.instance_id
}

output "ssm_session_command" {
  description = "AWS CLI command to open a Session Manager shell on the K3s node."
  value       = "aws ssm start-session --target ${module.compute.instance_id} --region ${var.aws_region}"
}
