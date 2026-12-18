import hashlib
import os
import re
from io import BytesIO
from xml.sax.saxutils import escape

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from .models import (
    Conclusion,
    Document,
    DocumentStatusHistory,
    DocumentTemplate,
    DocumentVersion,
)


VARIABLE_PATTERN = re.compile(r'\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}')


class DocumentTemplateError(ValidationError):
    pass


def get_template(template_type):
    template = DocumentTemplate.objects.filter(
        template_type=template_type,
        is_active=True,
    ).first()
    if not template:
        raise DocumentTemplateError(
            f'Активный шаблон для типа «{template_type}» не найден.'
        )
    unknown = set(VARIABLE_PATTERN.findall(template.content)) - {
        'document_number',
        'document_date',
        'customer_name',
        'executor_name',
        'customer_bin',
        'executor_bin',
        'contract_number',
        'work_description',
        'total_amount',
        'application_number',
        'application_title',
        'object_name',
        'conclusion_number',
        'conclusion_result',
    }
    if unknown:
        raise DocumentTemplateError(
            f'Шаблон содержит неизвестные переменные: {", ".join(sorted(unknown))}.'
        )
    return template


def _get_font():
    font_paths = [
        '/System/Library/Fonts/Supplemental/Arial.ttf',
        '/Library/Fonts/Arial.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    ]
    for font_path in font_paths:
        if os.path.exists(font_path):
            pdfmetrics.registerFont(TTFont('Cyrillic', font_path))
            return 'Cyrillic'
    return 'Helvetica'


def _object_data(source):
    from applications.models import Application
    from contracts.models import Contract
    from workflows.models import WorkCompletionAct

    common = {
        'document_number': '',
        'document_date': timezone.localdate().strftime('%d.%m.%Y'),
        'customer_name': '',
        'executor_name': '',
        'customer_bin': '',
        'executor_bin': '',
        'contract_number': '',
        'work_description': '',
        'total_amount': '',
        'application_number': '',
        'application_title': '',
        'object_name': '',
        'conclusion_number': '',
        'conclusion_result': '',
    }
    if isinstance(source, Application):
        customer = source.customer.counterparty
        executor = source.executor.counterparty if source.executor else None
        common.update({
            'application_number': source.registration_number,
            'application_title': source.title,
            'object_name': source.object_name,
            'customer_name': customer.display_name,
            'customer_bin': customer.iin_bin,
            'executor_name': executor.display_name if executor else '',
            'executor_bin': executor.iin_bin if executor else '',
            'work_description': source.description,
        })
    elif isinstance(source, Contract):
        common.update({
            'contract_number': source.registration_number,
            'application_number': source.application.registration_number,
            'customer_name': source.customer.counterparty.display_name,
            'executor_name': source.executor.counterparty.display_name,
            'customer_bin': source.customer.counterparty.iin_bin,
            'executor_bin': source.executor.counterparty.iin_bin,
            'work_description': source.work_description,
            'total_amount': f'{source.amount} {source.currency}',
            'object_name': source.application.object_name,
        })
    elif isinstance(source, WorkCompletionAct):
        common.update({
            'document_number': source.registration_number,
            'contract_number': source.contract.registration_number,
            'application_number': source.application.registration_number,
            'customer_name': source.customer.counterparty.display_name,
            'executor_name': source.executor.counterparty.display_name,
            'customer_bin': source.customer.counterparty.iin_bin,
            'executor_bin': source.executor.counterparty.iin_bin,
            'work_description': source.description,
            'total_amount': f'{source.amount} {source.contract.currency}',
        })
    elif isinstance(source, Conclusion):
        common.update({
            'conclusion_number': source.registration_number,
            'conclusion_result': source.get_final_result_display(),
            'customer_name': source.project.customer_name,
            'work_description': source.review_result,
        })
    return common


def render_template(template, data):
    def replace(match):
        key = match.group(1)
        if key not in data:
            raise DocumentTemplateError(
                f'Для переменной «{key}» нет данных.'
            )
        return str(data[key])

    return VARIABLE_PATTERN.sub(replace, template.content)


def render_pdf(title, body, document_number):
    buffer = BytesIO()
    font_name = _get_font()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    for style in styles.byName.values():
        style.fontName = font_name
    story = [
        Paragraph(escape(str(title)), styles['Title']),
        Paragraph(f'Регистрационный номер: {escape(str(document_number))}', styles['Normal']),
        Spacer(1, 5 * mm),
    ]
    for paragraph in body.splitlines():
        if paragraph.strip():
            story.append(Paragraph(escape(paragraph).replace('\n', '<br/>'), styles['Normal']))
            story.append(Spacer(1, 2 * mm))
    document.build(story)
    return buffer.getvalue()


def determine_document(source):
    from applications.models import Application
    from contracts.models import Contract
    from workflows.models import WorkCompletionAct

    if isinstance(source, Application):
        return 'application', 'application', 'Документ заявки'
    if isinstance(source, Contract):
        return 'contract', 'contract', 'Договор'
    if isinstance(source, WorkCompletionAct):
        return 'completion_act', 'completion_act', 'Акт выполненных работ'
    if isinstance(source, Conclusion):
        return 'conclusion', 'conclusion', 'Экспертное заключение'
    raise DocumentTemplateError('Тип связанного объекта не поддерживается.')


@transaction.atomic
def generate_document(source, author, reason='Автоматическое формирование'):
    template_type, document_type, title = determine_document(source)
    template = get_template(template_type)
    data = _object_data(source)

    if isinstance(source, Document):
        raise DocumentTemplateError('Объект документа нельзя использовать как источник.')

    ct = ContentType.objects.get_for_model(source, for_concrete_model=False)
    document = Document.objects.filter(
        content_type=ct,
        object_id=source.pk,
        document_type=document_type,
    ).first()

    data['document_number'] = (
        getattr(source, 'registration_number', '') or getattr(source, 'id', '')
    )
    rendered = render_template(template, data)
    pdf = render_pdf(title, rendered, str(data['document_number']))
    logical_payload = (
        template.template_type + '\n' + template.content + '\n' + rendered
    ).encode('utf-8')
    digest = hashlib.sha256(logical_payload).hexdigest()

    if document:
        latest = document.versions.order_by('-version_number').first()
        if latest and latest.sha256 == digest:
            return document, False
        if document.status in (
            Document.STATUS_AWAITING_APPROVAL,
            Document.STATUS_AWAITING_SIGNING,
            Document.STATUS_SIGNED,
        ):
            raise DocumentTemplateError(
                'Документ находится на согласовании или подписании и не может быть незаметно заменён.'
            )
        next_version = document.version + 1
        if document.file and latest:
            try:
                document.file.open('rb')
                previous_bytes = document.file.read()
                previous_name = os.path.basename(document.file.name)
                latest.file.save(
                    f'v{document.version}-{previous_name}',
                    ContentFile(previous_bytes),
                    save=False,
                )
                latest.save(update_fields=['file'])
            finally:
                if document.file.closed is False:
                    document.file.close()
    else:
        next_version = 1
        document_number = str(data['document_number'])
        project = getattr(source, 'project', None)
        if project is None:
            application = getattr(source, 'application', None)
            project = getattr(application, 'project', None) if application else None
        document = Document(
            title=title,
            document_number=document_number,
            document_type=document_type,
            project=project,
            uploaded_by=author,
            content_type=ct,
            object_id=source.pk,
            status=Document.STATUS_DRAFT,
            version=next_version,
        )
        if hasattr(source, 'application'):
            document.application = getattr(source, 'application', None)
        if template_type == 'application':
            document.application = source
            document.project = getattr(source, 'project', None)
        if hasattr(source, 'contract') and template_type == 'contract':
            document.contract = source
            document.application = source.application
            document.project = source.application.project
        if hasattr(source, 'contract') and template_type == 'completion_act':
            document.contract = source.contract
            document.completion_act = source
            document.work_execution = source.execution
        if isinstance(source, Conclusion):
            document.project = source.project
            document.expertise_case = source.expertise_case
            document.conclusion = source

    filename = f'{document_type}-{data["document_number"]}-v{next_version}.pdf'
    document.file.save(filename, ContentFile(pdf), save=False)
    document.status = Document.STATUS_FORMED
    document.version = next_version
    document.save()

    DocumentVersion.objects.create(
        document=document,
        version_number=next_version,
        file=document.file.name,
        created_by=author,
        reason=reason,
        sha256=digest,
    )
    DocumentStatusHistory.objects.create(
        document=document,
        status=document.get_status_display(),
        changed_by=author,
        comment=reason,
    )
    return document, True


def render_docx(title, metadata=None, sections=None, table=None, notes=None):
    """Формирует DOCX-документ из простой структуры данных.

    metadata — список пар (подпись, значение); sections — список пар
    (заголовок, текст); table — список строк, первая строка является шапкой;
    notes — список примечаний в конце документа.
    """
    from docx import Document as DocxDocument
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    document = DocxDocument()
    section = document.sections[0]
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.8)
    section.top_margin = Cm(1.6)
    section.bottom_margin = Cm(1.6)

    normal = document.styles['Normal']
    normal.font.name = 'Times New Roman'
    normal.font.size = Pt(11)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn('w:eastAsia'), 'Times New Roman')

    title_paragraph = document.add_paragraph()
    title_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title_paragraph.add_run(str(title))
    title_run.bold = True
    title_run.font.name = 'Times New Roman'
    title_run.font.size = Pt(14)

    for label, value in metadata or []:
        paragraph = document.add_paragraph()
        label_run = paragraph.add_run(f'{label}: ')
        label_run.bold = True
        paragraph.add_run(str(value if value not in (None, '') else '—'))

    for heading, body in sections or []:
        heading_paragraph = document.add_paragraph()
        heading_run = heading_paragraph.add_run(str(heading))
        heading_run.bold = True
        heading_run.font.size = Pt(12)
        for line in str(body or '').split('\n'):
            document.add_paragraph(line)

    if table:
        docx_table = document.add_table(rows=0, cols=len(table[0]))
        docx_table.style = 'Table Grid'
        for row_index, row in enumerate(table):
            cells = docx_table.add_row().cells
            for index, value in enumerate(row):
                cells[index].text = str(value if value not in (None, '') else '—')
                if row_index == 0:
                    for paragraph in cells[index].paragraphs:
                        for run in paragraph.runs:
                            run.bold = True

    for note in notes or []:
        paragraph = document.add_paragraph()
        run = paragraph.add_run(str(note))
        run.italic = True
        run.font.size = Pt(9)

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
