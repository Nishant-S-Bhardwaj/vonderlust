{{- define "vonderlust.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "vonderlust.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "vonderlust.labels" -}}
app.kubernetes.io/name: {{ include "vonderlust.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{- end -}}

{{- define "vonderlust.selectorLabels" -}}
app.kubernetes.io/name: {{ include "vonderlust.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/* Component name: (list $ "post-service") */}}
{{- define "vonderlust.componentName" -}}
{{- printf "%s-%s" (include "vonderlust.fullname" (index . 0)) (index . 1) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* Image reference: (list $ .Values.postService.image) */}}
{{- define "vonderlust.image" -}}
{{- $root := index . 0 -}}
{{- $image := index . 1 -}}
{{- $tag := default $root.Chart.AppVersion (default $root.Values.image.tag $image.tag) -}}
{{- if $root.Values.image.registry -}}
{{- printf "%s/%s:%s" $root.Values.image.registry $image.repository $tag -}}
{{- else -}}
{{- printf "%s:%s" $image.repository $tag -}}
{{- end -}}
{{- end -}}

{{- define "vonderlust.secretName" -}}
{{- if .Values.secrets.existingSecret -}}
{{- .Values.secrets.existingSecret -}}
{{- else -}}
{{- printf "%s-secrets" (include "vonderlust.fullname" .) -}}
{{- end -}}
{{- end -}}

{{- define "vonderlust.depsSecretName" -}}
{{- printf "%s-deps" (include "vonderlust.fullname" .) -}}
{{- end -}}

{{- define "vonderlust.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "vonderlust.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{- define "vonderlust.podSecurityContext" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
fsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "vonderlust.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop:
    - ALL
{{- end -}}

{{/* Env shared by the Python services: (list $ "POSTS_DATABASE_URL") */}}
{{- define "vonderlust.backendEnv" -}}
{{- $root := index . 0 -}}
- name: DATABASE_URL
  valueFrom:
    secretKeyRef:
      name: {{ include "vonderlust.secretName" $root }}
      key: {{ index . 1 }}
- name: RABBITMQ_URL
  valueFrom:
    secretKeyRef:
      name: {{ include "vonderlust.secretName" $root }}
      key: RABBITMQ_URL
- name: REDIS_URL
  valueFrom:
    secretKeyRef:
      name: {{ include "vonderlust.secretName" $root }}
      key: REDIS_URL
      optional: true
{{- end -}}

{{- define "vonderlust.awsEnv" -}}
- name: AWS_ACCESS_KEY_ID
  valueFrom:
    secretKeyRef:
      name: {{ include "vonderlust.secretName" . }}
      key: AWS_ACCESS_KEY_ID
      optional: true
- name: AWS_SECRET_ACCESS_KEY
  valueFrom:
    secretKeyRef:
      name: {{ include "vonderlust.secretName" . }}
      key: AWS_SECRET_ACCESS_KEY
      optional: true
{{- end -}}

{{/* Roll pods when config or chart-managed secrets change. */}}
{{- define "vonderlust.checksums" -}}
checksum/config: {{ include (print .Template.BasePath "/configmap.yaml") . | sha256sum }}
checksum/secret: {{ include (print .Template.BasePath "/secret.yaml") . | sha256sum }}
{{- end -}}

{{- define "vonderlust.tmpVolume" -}}
- name: tmp
  emptyDir:
    sizeLimit: 64Mi
{{- end -}}

{{- define "vonderlust.tmpMount" -}}
- name: tmp
  mountPath: /tmp
{{- end -}}
