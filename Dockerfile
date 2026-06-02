# Use the official AWS Lambda Python 3.11 base image
FROM public.ecr.aws/lambda/python:3.11

# Copy requirements.txt into the container
COPY requirements.txt ${LAMBDA_TASK_ROOT}

# Install dependencies directly into the Lambda task directory
RUN pip install -r requirements.txt

# Copy your actual Python code file into the Lambda task directory
COPY lambda_function.py ${LAMBDA_TASK_ROOT}

# Set the execution entry point to your file name + handler function
CMD [ "lambda_function.lambda_handler" ]