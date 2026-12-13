terraform {
  required_version = "~> 1.17"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # State bucket is bootstrapped once by CLI (see README "Infrastructure as Code");
  # it is not managed here because Terraform can't manage the bucket holding its own state.
  # State contains the Lambda's env var secrets: bucket is private, encrypted, and versioned.
  backend "s3" {
    bucket       = "smile-snap-tfstate-7ba28e93"
    key          = "smile-snap/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = "us-east-1"
}
