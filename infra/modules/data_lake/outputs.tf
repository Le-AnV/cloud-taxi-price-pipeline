output "bucket_name" {
  description = "Name of the data-lake S3 bucket."
  value       = aws_s3_bucket.lake.id
}

output "bucket_arn" {
  description = "ARN of the data-lake S3 bucket."
  value       = aws_s3_bucket.lake.arn
}
