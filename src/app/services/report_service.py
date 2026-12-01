import csv
from datetime import date, datetime
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.app.schemas.report import ReportFormat, ReportType
from src.app.services.dashboard_service import DashboardService


CONTENT_TYPES = {
    ReportFormat.CSV: "text/csv; charset=utf-8",
    ReportFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ReportFormat.PDF: "application/pdf",
}

# Nomes legíveis em português para os campos persistidos pela API.
_COLUMN_LABELS = {
    "date": "Data",
    "day": "Dia",
    "line_id": "Identificador da linha",
    "line_code": "Linha",
    "line_name": "Linha",
    "route": "Rota",
    "scheduled_trips": "Viagens programadas",
    "completed_trips": "Viagens realizadas",
    "cancelled_trips": "Viagens canceladas",
    "vehicles_operated": "Veículos em operação",
    "max_vehicles_in_service": "Máximo de veículos em serviço",
    "productive_km": "Quilometragem produtiva",
    "deadhead_km": "Quilometragem ociosa",
    "total_km": "Quilometragem total",
    "morning_scheduled": "Viagens programadas pela manhã",
    "morning_completed": "Viagens realizadas pela manhã",
    "afternoon_scheduled": "Viagens programadas à tarde",
    "afternoon_completed": "Viagens realizadas à tarde",
    "night_scheduled": "Viagens programadas à noite",
    "night_completed": "Viagens realizadas à noite",
    "passengers": "Passageiros",
    "passenger_count": "Quantidade de passageiros",
    "fare_gate": "Passageiros pela catraca",
    "prepaid": "Passageiros com crédito antecipado",
    "non_paying": "Passageiros não pagantes",
    "paying_passengers": "Passageiros pagantes",
    "non_paying_passengers": "Passageiros não pagantes",
    "revenue": "Receita",
    "sales": "Vendas",
    "usage": "Créditos utilizados",
    "credits_transferred": "Créditos transferidos",
    "system_balance": "Saldo do sistema",
    "circulating_credit": "Crédito circulante",
    "cost": "Custo",
    "expenses": "Despesas",
    "amount": "Valor",
    "category": "Categoria",
    "description": "Descrição",
    "status": "Status",
    "type": "Tipo",
    "created_at": "Criado em",
    "updated_at": "Atualizado em",
    "vehicle_id": "Identificador do veículo",
    "vehicle": "Veículo",
    "alerts": "Alertas",
    "open_alerts": "Alertas em aberto",
    "severity": "Gravidade",
    "rule_code": "Regra",
    "metric": "Indicador",
    "observed_value": "Valor observado",
    "expected_value": "Valor esperado",
    "source": "Origem dos dados",
    "completion_rate": "Índice de cumprimento",
    "missing_trips": "Viagens não realizadas",
    "sem_dados": "Sem dados",
}


def _rotular_coluna(column: str) -> str:
    if column in _COLUMN_LABELS:
        return _COLUMN_LABELS[column]
    return " ".join(part.capitalize() for part in column.replace("-", "_").split("_"))


def _plain(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    return value


class ReportService:
    def __init__(
        self,
        operations,
        passengers,
        financials,
        alerts,
        output_dir: str,
    ):
        self.operations = operations
        self.passengers = passengers
        self.financials = financials
        self.alerts = alerts
        self.output_dir = Path(output_dir).resolve()

    def generate(
        self,
        report_id: str,
        report_type: ReportType,
        report_format: ReportFormat,
        start_date: date,
        end_date: date,
    ) -> dict[str, str]:
        title, rows = self._rows(report_type, start_date, end_date)
        normalized = [
            {key: _plain(value) for key, value in row.items() if key != "senha_hash"}
            for row in rows
        ]
        content = {
            ReportFormat.CSV: self._csv,
            ReportFormat.XLSX: self._xlsx,
            ReportFormat.PDF: lambda values: self._pdf(title, values),
        }[report_format](normalized)
        title_slug = {
            ReportType.OPERATIONS: "operacao_da_frota",
            ReportType.PASSENGERS: "analise_de_passageiros",
            ReportType.FINANCIALS: "indicadores_financeiros",
            ReportType.ALERTS: "alertas_operacionais",
            ReportType.CONSOLIDATED: "consolidado_semob_scs",
        }.get(report_type, "relatorio_semob_scs")
        file_name = (
            f"relatorio_{title_slug}_{start_date.isoformat()}_{end_date.isoformat()}-"
            f"{report_id}.{report_format.value}"
        )
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / file_name).write_bytes(content)
        return {
            "file_name": file_name,
            "content_type": CONTENT_TYPES[report_format],
        }

    def path(self, file_name: str) -> Path:
        safe_name = Path(file_name).name
        return (self.output_dir / safe_name).resolve()

    def _rows(
        self, report_type: ReportType, start_date: date, end_date: date
    ) -> tuple[str, list[dict[str, Any]]]:
        if report_type == ReportType.OPERATIONS:
            return "Operação da Frota", self.operations.find_range(start_date, end_date)
        if report_type == ReportType.PASSENGERS:
            return "Análise de Passageiros", self.passengers.find_range(start_date, end_date)
        if report_type == ReportType.FINANCIALS:
            return "Indicadores Financeiros", self.financials.find_range(start_date, end_date)
        if report_type == ReportType.ALERTS:
            return "Alertas Operacionais", self.alerts.find_range(start_date, end_date)

        overview = DashboardService(
            self.operations, self.passengers, self.financials, self.alerts
        ).overview(start_date, end_date)
        return "Consolidado SEMOB-SCS", overview["daily"]

    @staticmethod
    def _columns(rows: list[dict[str, Any]]) -> list[str]:
        columns: list[str] = []
        for row in rows:
            for key in row:
                if key not in columns:
                    columns.append(key)
        return columns or ["sem_dados"]

    def _csv(self, rows: list[dict[str, Any]]) -> bytes:
        columns = self._columns(rows)
        labels = [_rotular_coluna(column) for column in columns]
        stream = StringIO(newline="")
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(labels)
        writer.writerows([[row.get(column, "") for column in columns] for row in rows])
        return stream.getvalue().encode("utf-8-sig")

    def _xlsx(self, rows: list[dict[str, Any]]) -> bytes:
        columns = self._columns(rows)
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "SEMOB-SCS"
        sheet.append([_rotular_coluna(column) for column in columns])
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="273469")
        for row in rows:
            sheet.append([row.get(column) for column in columns])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for column in sheet.columns:
            width = min(max(len(str(cell.value or "")) for cell in column) + 2, 45)
            sheet.column_dimensions[column[0].column_letter].width = width
        stream = BytesIO()
        workbook.save(stream)
        return stream.getvalue()

    def _pdf(self, title: str, rows: list[dict[str, Any]]) -> bytes:
        columns = self._columns(rows)[:10]
        labels = [_rotular_coluna(column) for column in columns]
        stream = BytesIO()
        document = SimpleDocTemplate(
            stream,
            pagesize=landscape(A4),
            leftMargin=24,
            rightMargin=24,
            topMargin=24,
            bottomMargin=24,
        )
        styles = getSampleStyleSheet()
        data = [labels]
        data.extend(
            [[str(row.get(column, ""))[:60] for column in columns] for row in rows[:1000]]
        )
        table = Table(data, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#273469")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 7),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F6FA")]),
                ]
            )
        )
        document.build(
            [Paragraph(title, styles["Title"]), Spacer(1, 12), table]
        )
        return stream.getvalue()
