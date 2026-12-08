variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

variable "vpc_cidr" {
  type = string
}

variable "ami_id" {
  type = string
}

variable "nat_instance_type" {
  type = string
}

variable "ingress_nodeport" {
  type = number
}

variable "common_tags" {
  type = map(string)
}
