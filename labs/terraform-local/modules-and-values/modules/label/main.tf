variable "name" {
  type = string
}

variable "replicas" {
  type = number
}

locals {
  display_name = upper(var.name)
}

resource "terraform_data" "label" {
  input = {
    name     = local.display_name
    replicas = var.replicas
  }
}

output "display_name" {
  value = terraform_data.label.output.name
}

output "replicas" {
  value = terraform_data.label.output.replicas
}
