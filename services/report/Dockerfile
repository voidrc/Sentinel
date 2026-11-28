FROM golang:1.24-alpine AS build
WORKDIR /src
COPY go.mod ./
COPY main.go ./
COPY internal ./internal
RUN CGO_ENABLED=0 go build -o /out/report .

FROM alpine:3.20
RUN adduser -D -u 1000 report && mkdir -p /data && chown report:report /data
USER report
WORKDIR /home/report
COPY --from=build /out/report /usr/local/bin/report
EXPOSE 8095
ENTRYPOINT ["report"]
