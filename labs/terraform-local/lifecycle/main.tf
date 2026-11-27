terraform {
  required_version = ">= 1.6.0, < 1.13.0"
}

variable "label" {
  type    = string
  default = "blue"
}

variable "generation" {
  type    = number
  default = 1
}

resource "terraform_data" "release" {
  input            = var.label
  triggers_replace = var.generation
}

output "label" {
  value = terraform_data.release.output
}
