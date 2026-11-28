terraform {
  required_version = ">= 1.6.0, < 1.13.0"
}

variable "release" {
  type = object({
    name     = string
    replicas = number
  })
  default = { name = "cedar", replicas = 2 }
  validation {
    condition     = var.release.replicas >= 1 && var.release.replicas <= 3 && floor(var.release.replicas) == var.release.replicas
    error_message = "Choose an integer replica count from one through three for this local exercise."
  }
}

module "label" {
  source   = "./modules/label"
  name     = var.release.name
  replicas = var.release.replicas
}

output "display_name" {
  value = module.label.display_name
}

output "replicas" {
  value = module.label.replicas
}
