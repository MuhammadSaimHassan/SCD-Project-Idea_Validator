pipeline {
  agent {
    node {
      label 'built-in'
      customWorkspace '/workspace/project'
    }
  }

  options {
    timestamps()
    disableConcurrentBuilds()
  }

  triggers {
    cron('H 2 * * *')
  }

  parameters {
    booleanParam(
      name: 'RUN_INTENTIONAL_FAILURE',
      defaultValue: false,
      description: 'Run one stage that deliberately fails to demonstrate Jenkins failure handling'
    )
  }

  environment {
    COMPOSE_PROJECT_NAME = "iv-jenkins-build-${env.BUILD_NUMBER}"
    IMAGE_TAG = "${env.BUILD_NUMBER}"
    PYTHON_VENV = "/var/jenkins_home/venvs/idea-validator-${env.BUILD_NUMBER}"
    UI_WORKDIR = "/var/jenkins_home/ui-workspace-${env.BUILD_NUMBER}"
    POSTGRES_PASSWORD = 'jenkins-compose-test-password'
    JWT_SECRET = 'jenkins-compose-test-jwt-secret'
    SNAPSHOT_FIXTURE = 'fixture'
    DATABASE_URL = "sqlite:////tmp/idea-validator-ci-${env.BUILD_NUMBER}.db"
  }

  stages {
    stage('Toolchain') {
      steps {
        sh '''
          set -e
          python3 --version
          node --version
          npm --version
          docker version
          docker-compose version
          kubectl version --client=true
        '''
      }
    }

    stage('Python lint and tests') {
      steps {
        sh '''
          set -e
          mkdir -p build-reports
          python3 -m venv "$PYTHON_VENV"
          "$PYTHON_VENV/bin/python" -m pip install --disable-pip-version-check -r requirements-dev.txt
          "$PYTHON_VENV/bin/ruff" check .
          "$PYTHON_VENV/bin/mypy" shared services
          "$PYTHON_VENV/bin/pytest" -q --junitxml=build-reports/python-tests.xml
        '''
      }
      post {
        always {
          junit allowEmptyResults: true, testResults: 'build-reports/python-tests.xml'
        }
      }
    }

    stage('UI tests') {
      steps {
        sh '''
          set -e
          mkdir -p "$UI_WORKDIR"
          find services/ui -mindepth 1 -maxdepth 1 \
            ! -name node_modules ! -name .next -print |
            while IFS= read -r item; do
              cp -a "$item" "$UI_WORKDIR/"
            done
          cd "$UI_WORKDIR"
          npm ci
          npm run typecheck
          npm test
          npm run build
        '''
      }
    }

    stage('Manifest validation') {
      steps {
        sh '''
          set -e
          docker-compose config -q
          kubectl kustomize k8s > build-reports/idea-validator-k8s.yaml
          printf '\n---\n' >> build-reports/idea-validator-k8s.yaml
          cat k8s/snapshot-loader.yaml >> build-reports/idea-validator-k8s.yaml
          printf '\n---\n' >> build-reports/idea-validator-k8s.yaml
          cat k8s/evaluation-loader.yaml >> build-reports/idea-validator-k8s.yaml
          printf '\n---\n' >> build-reports/idea-validator-k8s.yaml
          cat k8s/qdrant.yaml >> build-reports/idea-validator-k8s.yaml
          cat build-reports/idea-validator-k8s.yaml | docker run --rm -i \
            ghcr.io/yannh/kubeconform:v0.6.7 -strict -summary -
        '''
      }
    }

    stage('Compose build and smoke') {
      steps {
        sh '''
          set -e
          mkdir -p data/snapshot
          cp eval/retrieval/eval_cards.jsonl data/snapshot/cards.jsonl
          docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml build
          docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml up -d --wait --wait-timeout 240
          docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml ps
          docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml exec -T gateway \
            python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/ready')"
          docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml exec -T ui \
            wget -qO- http://127.0.0.1:8080/health
          docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml exec -T ui \
            wget -qO- http://127.0.0.1:8080/api/ready
          docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml exec -T gateway python -c "from sqlalchemy import inspect; from services.gateway.src.db.session import build_engine; from services.gateway.src.config import GatewaySettings; tables=set(inspect(build_engine(GatewaySettings().database_url)).get_table_names()); assert {'users','profiles','runs','alembic_version'} <= tables, tables"
          docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml exec -T kb python -c "import json; from urllib.request import urlopen; r=json.load(urlopen('http://127.0.0.1:8000/ready')); assert r['cards_indexed'] > 0, r"
          if docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml exec -T gateway python -c "import urllib.request; urllib.request.urlopen('https://example.com', timeout=5)" >/dev/null 2>&1; then
            echo "Gateway unexpectedly has internet egress"
            exit 1
          fi
          docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml exec -T tools python -c "import urllib.request; r=urllib.request.urlopen('https://example.com',timeout=10); assert r.status==200"
        '''
      }
      post {
        always {
          sh '''
            docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml logs --no-color > build-reports/compose.log 2>&1 || true
            docker-compose -f docker-compose.yml -f jenkins/docker-compose-smoke.override.yml down --remove-orphans || true
          '''
          archiveArtifacts allowEmptyArchive: true, artifacts: 'build-reports/**'
        }
      }
    }

    stage('Prepare release tags') {
      when { branch 'main' }
      steps {
        script {
          env.GIT_SHA = sh(returnStdout: true, script: 'git rev-parse --short=12 HEAD').trim()
          env.RELEASE_TAG = "${env.BUILD_NUMBER}-${env.GIT_SHA}"
        }
        sh '''
          set -eu
          test -n "${REGISTRY_HOST:-}" || { echo "REGISTRY_HOST must be configured in Jenkins"; exit 2; }
          test -n "${REGISTRY_NAMESPACE:-}" || { echo "REGISTRY_NAMESPACE must be configured in Jenkins"; exit 2; }
          test -n "$GIT_SHA"
          test -n "$RELEASE_TAG"
          printf 'Publishing release %s (commit %s)\n' "$RELEASE_TAG" "$GIT_SHA"
        '''
      }
    }

    stage('Tag and push release images') {
      when { branch 'main' }
      steps {
        withCredentials([usernamePassword(
          credentialsId: 'container-registry',
          usernameVariable: 'REGISTRY_USER',
          passwordVariable: 'REGISTRY_PASSWORD'
        )]) {
          sh '''
            set -eu
            export DOCKER_CONFIG="$(mktemp -d)"
            trap 'docker logout "$REGISTRY_HOST" >/dev/null 2>&1 || true; rm -rf "$DOCKER_CONFIG"' EXIT
            printf '%s' "$REGISTRY_PASSWORD" | docker login "$REGISTRY_HOST" --username "$REGISTRY_USER" --password-stdin
            for service in agentops verdict scorer validators critic tools kb analyst orchestrator gateway ui; do
              source="idea-validator/$service:$BUILD_NUMBER"
              for tag in "$RELEASE_TAG" "$GIT_SHA"; do
                target="$REGISTRY_HOST/$REGISTRY_NAMESPACE/$service:$tag"
                docker tag "$source" "$target"
                docker push "$target"
              done
            done
          '''
        }
      }
    }

    stage('Deploy to Kubernetes') {
      when { branch 'main' }
      steps {
        withCredentials([
          usernamePassword(
            credentialsId: 'container-registry',
            usernameVariable: 'REGISTRY_USER',
            passwordVariable: 'REGISTRY_PASSWORD'
          ),
          file(credentialsId: 'idea-validator-kubeconfig', variable: 'KUBECONFIG')
        ]) {
          sh '''
            set -eu
            export DOCKER_CONFIG="$(mktemp -d)"
            trap 'docker logout "$REGISTRY_HOST" >/dev/null 2>&1 || true; rm -rf "$DOCKER_CONFIG"' EXIT
            printf '%s' "$REGISTRY_PASSWORD" | docker login "$REGISTRY_HOST" --username "$REGISTRY_USER" --password-stdin
            kubectl apply -f k8s/namespace.yaml
            kubectl create secret generic registry-pull -n idea-validator \\
              --from-file=.dockerconfigjson="$DOCKER_CONFIG/config.json" \\
              --type=kubernetes.io/dockerconfigjson --dry-run=client -o yaml | kubectl apply -f -
            kubectl patch serviceaccount default -n idea-validator --type=merge \\
              -p '{"imagePullSecrets":[{"name":"registry-pull"}]}'
            mkdir -p build-reports
            kubectl kustomize k8s > build-reports/release-manifests.yaml
            python3 jenkins/render_release_manifests.py build-reports/release-manifests.yaml
            kubectl apply -f build-reports/release-manifests.yaml
            for deployment in agentops verdict scorer validators critic tools kb analyst orchestrator gateway ui; do
              kubectl rollout status "deployment/$deployment" -n idea-validator --timeout=300s
            done
          '''
        }
      }
    }

    stage('Kubernetes smoke test') {
      when { branch 'main' }
      steps {
        withCredentials([file(credentialsId: 'idea-validator-kubeconfig', variable: 'KUBECONFIG')]) {
          sh '''
            set -eu
            kubectl exec deployment/gateway -n idea-validator -- python -c "import json,urllib.request; r=json.load(urllib.request.urlopen('http://127.0.0.1:8000/ready',timeout=10)); assert r['status']=='ready',r"
            kubectl exec deployment/orchestrator -n idea-validator -- python -c "import json,urllib.request; r=json.load(urllib.request.urlopen('http://127.0.0.1:8000/ready',timeout=10)); assert r['status']=='ready',r"
            kubectl exec deployment/kb -n idea-validator -- python -c "import json,urllib.request; r=json.load(urllib.request.urlopen('http://127.0.0.1:8000/ready',timeout=10)); assert r['cards_indexed']>0,r"
            kubectl exec deployment/ui -n idea-validator -- wget -qO- http://127.0.0.1:8080/health
          '''
        }
      }
    }

    stage('Nightly verdict evaluation') {
      when {
        anyOf {
          triggeredBy 'TimerTrigger'
          expression { return env.BUILD_CAUSE?.contains('TIMERTRIGGER') }
        }
      }
      steps {
        sh '''
          set -e
          mkdir -p build-reports
          "$PYTHON_VENV/bin/python" -m pytest eval/retrieval -q --junitxml=build-reports/nightly-retrieval.xml
          if [ -f eval/verdict/labeled_ideas.jsonl ]; then
            "$PYTHON_VENV/bin/python" -m eval.verdict.cli | tee build-reports/nightly-verdict-evaluation.log
          else
            echo "Nightly verdict evaluation skipped: eval/verdict/labeled_ideas.jsonl is absent" | tee build-reports/nightly-verdict-evaluation.log
          fi
        '''
      }
      post {
        always {
          junit allowEmptyResults: true, testResults: 'build-reports/nightly-retrieval.xml'
          archiveArtifacts allowEmptyArchive: true, artifacts: 'build-reports/nightly-*'
        }
      }
    }

    stage('Intentional failure demonstration') {
      when {
        expression { return params.RUN_INTENTIONAL_FAILURE }
      }
      steps {
        sh '''
          set -e
          echo "This Jenkins run is intentionally failing."
          exit 73
        '''
      }
    }
  }

  post {
    success {
      echo "Jenkins pipeline completed successfully"
    }
    failure {
      echo "Jenkins pipeline failed; see stage and archived logs"
    }
  }
}
