variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "private_data_subnet_ids" {
  type = list(string)
}

variable "primary_availability_zone" {
  type = string
}

variable "k8s_security_group_id" {
  type = string
}

variable "engine" {
  type = string
}

variable "engine_major_version" {
  type = string
}

variable "parameter_group_family" {
  type = string
}

variable "instance_class" {
  type = string
}

variable "db_name" {
  type = string
}

variable "username" {
  type      = string
  sensitive = true
}

variable "password" {
  type      = string
  sensitive = true
  nullable  = true
}

variable "snapshot_identifier" {
  type     = string
  default  = null
  nullable = true
}

variable "port" {
  type = number
}

variable "allocated_storage" {
  type = number
}

variable "deletion_protection" {
  type = bool
}

variable "skip_final_snapshot" {
  type = bool
}

variable "common_tags" {
  type = map(string)
}
