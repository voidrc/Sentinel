FROM golang:1.24-alpine AS build
WORKDIR /src
COPY go.mod ./
COPY main.go ./
RUN CGO_ENABLED=0 go build -o /out/prefilter .

FROM alpine:3.20
RUN adduser -D -u 1000 prefilter
USER prefilter
COPY --from=build /out/prefilter /usr/local/bin/prefilter
EXPOSE 8088
ENTRYPOINT ["prefilter"]
