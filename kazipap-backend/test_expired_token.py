from main import create_expired_test_token

# Replace 3 with the ID of your staff account.
token = create_expired_test_token(3, "staff")

with open("expired_test_token.txt", "w") as file:
    file.write(token)

print("Expired test token created successfully.")