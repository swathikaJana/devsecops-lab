# INSECURE Terraform (caught by Checkov / tfsec / Trivy config)
# You do NOT need an AWS account: scanners read this file, nothing is created.

provider "aws" {
  region = "us-east-1"
}

# VULN: S3 bucket readable by the whole internet, no encryption, no versioning, no logging
resource "aws_s3_bucket" "customer_data" {
  bucket = "demo-customer-data-bucket"
}

resource "aws_s3_bucket_acl" "customer_data" {
  bucket = aws_s3_bucket.customer_data.id
  acl    = "public-read"
}

# VULN: SSH open to 0.0.0.0/0 (the whole internet)
resource "aws_security_group" "web" {
  name        = "web-sg"
  description = "web"

  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# VULN: IMDSv1 allowed (the Capital One attack path), unencrypted root disk
resource "aws_instance" "web" {
  ami                    = "ami-0abcdef1234567890"
  instance_type          = "t3.micro"
  vpc_security_group_ids = [aws_security_group.web.id]
}

# VULN: Wildcard IAM policy - "admin for everything"
resource "aws_iam_policy" "app" {
  name = "app-policy"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "*"
      Resource = "*"
    }]
  })
}
