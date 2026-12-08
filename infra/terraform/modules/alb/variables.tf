variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "public_subnet_ids" {
  type = list(string)
}

variable "alb_security_group_id" {
  type = string
}

variable "k3s_instance_id" {
  type = string
}

variable "ingress_nodeport" {
  type = number
}

variable "https_certificate_arn" {
  type     = string
  default  = null
  nullable = true
}

variable "deletion_protection" {
  type    = bool
  default = false
}

variable "common_tags" {
  type = map(string)
}
