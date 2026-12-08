variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

variable "ami_id" {
  type = string
}

variable "instance_type" {
  type = string
}

variable "subnet_id" {
  type = string
}

variable "private_ip" {
  type = string
}

variable "security_group_id" {
  type = string
}

variable "media_bucket_arn" {
  description = "ARN of the private media bucket."
  type        = string
}

variable "media_policy_name" {
  description = "Inline S3 policy name attached to the K3s node role."
  type        = string
}

variable "media_bucket_actions" {
  description = "S3 actions scoped to the media bucket ARN."
  type        = list(string)
}

variable "media_object_actions" {
  description = "S3 actions scoped to media objects in the bucket."
  type        = list(string)
}

variable "common_tags" {
  type = map(string)
}
