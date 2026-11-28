terraform {
  required_version = ">= 1.6.0, < 1.13.0"
}

# Deliberately fictional. Never replace this with a real credential.
variable "demo_token" {
  type      = string
  default   = "demo-only-cedar"
  sensitive = true
}

resource "terraform_data" "example" {
  input = var.demo_token
}

output "demo_token" {
  value     = terraform_data.example.output
  sensitive = true
}
