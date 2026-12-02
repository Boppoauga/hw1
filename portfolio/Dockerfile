# fase 1: compila il binario in un'immagine con il compilatore Go
FROM golang:1.26 AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -o /portfolio .

# fase 2: solo il binario, in un'immagine minima (niente compilatore, pochi MB)
FROM gcr.io/distroless/static-debian12
COPY --from=build /portfolio /portfolio
ENTRYPOINT ["/portfolio"]
