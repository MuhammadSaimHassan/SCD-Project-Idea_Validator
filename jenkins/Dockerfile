FROM jenkins/jenkins:lts-jdk17

USER root

COPY jenkins/plugins.txt /usr/share/jenkins/ref/plugins.txt
RUN jenkins-plugin-cli --plugin-file /usr/share/jenkins/ref/plugins.txt

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
      curl \
      docker.io \
      docker-cli \
      docker-compose \
      git \
      kubernetes-client \
      nodejs \
      npm \
      python3 \
      python3-pip \
      python3-venv \
    && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /usr/local/lib/docker/cli-plugins \
    && printf '%s\n' '#!/bin/sh' 'if [ "$1" = "docker-cli-plugin-metadata" ]; then' '  echo "{\"SchemaVersion\":\"0.1.0\",\"Vendor\":\"Idea Validator\",\"Version\":\"1.29\",\"ShortDescription\":\"Docker Compose compatibility wrapper\"}"' 'else' '  exec /usr/bin/docker-compose "$@"' 'fi' \
      > /usr/local/lib/docker/cli-plugins/docker-compose \
    && chmod 0755 /usr/local/lib/docker/cli-plugins/docker-compose

USER jenkins
