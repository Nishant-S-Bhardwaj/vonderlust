output "instance_id" {
  value = aws_instance.k3s.id
}

output "private_ip" {
  value = aws_instance.k3s.private_ip
}

output "iam_role_arn" {
  value = aws_iam_role.k3s.arn
}

output "media_iam_policy_name" {
  description = "Name of the inline S3 media policy attached to the K3s role."
  value       = aws_iam_role_policy.s3_media.name
}
