.PHONY: install run test lint docker-build docker-up docker-down clean

install:
	pip install -r requirements-dev.txt

run:
	uvicorn app.main:app --reload --port 8000

test:
	pytest -v

lint:
	ruff check app tests

docker-build:
	docker build -t employee-management-api:1.0.0 .

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down

clean:
	rm -f employees.db
	find . -type d -name __pycache__ -exec rm -rf {} +

# --- Kubernetes ---------------------------------------------------------
.PHONY: k8s-build k8s-apply k8s-status k8s-scale k8s-rollout k8s-rollback k8s-logs k8s-delete

k8s-build:
	docker build -t employee-management-api:1.0.0 .

k8s-apply:
	kubectl apply -k k8s/
	kubectl rollout status deployment/employee-api -n employee-api

k8s-status:
	kubectl get all,configmap,secret,pvc,ingress -n employee-api

k8s-scale:
	kubectl scale deployment/employee-api -n employee-api --replicas=$(REPLICAS)

k8s-rollout:
	kubectl set image deployment/employee-api employee-api=employee-management-api:$(TAG) -n employee-api
	kubectl rollout status deployment/employee-api -n employee-api

k8s-rollback:
	kubectl rollout undo deployment/employee-api -n employee-api
	kubectl rollout status deployment/employee-api -n employee-api

k8s-logs:
	kubectl logs -n employee-api -l app=employee-api --tail=100 -f

k8s-delete:
	kubectl delete -k k8s/
