#!/usr/bin/env bash
# Rigenera il codice dal .proto. Serve solo quando cambia proto/portfolio.proto;
# il codice generato e' nel repository, quindi la build Docker non ha bisogno di protoc.
#
# Requisiti: pip install grpcio-tools ; go install google.golang.org/protobuf/cmd/protoc-gen-go@latest
#            go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@latest
set -euo pipefail
cd "$(dirname "$0")/.."

# Go, per portfolio
mkdir -p portfolio/gen/portfoliov1
python -m grpc_tools.protoc -I proto \
  --go_out=portfolio/gen/portfoliov1 --go_opt=paths=source_relative \
  --go-grpc_out=portfolio/gen/portfoliov1 --go-grpc_opt=paths=source_relative \
  proto/portfolio.proto

# Python, per orders
mkdir -p orders/app/gen
python -m grpc_tools.protoc -I proto \
  --python_out=orders/app/gen --pyi_out=orders/app/gen --grpc_python_out=orders/app/gen \
  proto/portfolio.proto
# l'import generato e' assoluto ("import portfolio_pb2"): lo rendiamo relativo al pacchetto
sed -i.bak 's/^import portfolio_pb2/from . import portfolio_pb2/' orders/app/gen/portfolio_pb2_grpc.py
rm -f orders/app/gen/*.bak
touch orders/app/gen/__init__.py
