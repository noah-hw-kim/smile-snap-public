resource "aws_lambda_function" "api" {
  function_name = "smile-snap-api"
  role          = aws_iam_role.lambda_exec.arn
  runtime       = "python3.14"
  architectures = ["x86_64"]
  handler       = "main.handler"
  memory_size   = 512
  timeout       = 60

  # Code is deployed by GitHub Actions (.github/workflows/ci-cd.yml) to this S3 key.
  s3_bucket = aws_s3_bucket.app.id
  s3_key    = "deployments/deployment.zip"

  lifecycle {
    # Terraform owns configuration; CI owns code. Env vars hold secrets and are set
    # outside Terraform (console/CLI) so they never appear in .tf files or plan output.
    ignore_changes = [s3_bucket, s3_key, s3_object_version, source_code_hash, environment]
  }
}

resource "aws_lambda_function_url" "api" {
  function_name      = aws_lambda_function.api.function_name
  authorization_type = "NONE" # Firebase JWT auth is enforced inside FastAPI
}

# A public Function URL needs both statements.
resource "aws_lambda_permission" "url_public_access" {
  statement_id           = "FunctionURLAllowPublicAccess"
  function_name          = aws_lambda_function.api.function_name
  action                 = "lambda:InvokeFunctionUrl"
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "url_invoke_function" {
  statement_id             = "FunctionURLAllowInvokeAction"
  function_name            = aws_lambda_function.api.function_name
  action                   = "lambda:InvokeFunction"
  principal                = "*"
  invoked_via_function_url = true
}

resource "aws_cloudwatch_log_group" "api" {
  name = "/aws/lambda/smile-snap-api"
}
