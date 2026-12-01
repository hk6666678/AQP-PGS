def map_headers[Cell](headers: tuple[Cell, ...], aliases: dict[str, str]) -> tuple[tuple[Cell | str, ...], dict[str, str]]:
    mapping: dict[str, str] = {str(header): aliases[header] for header in headers if isinstance(header, str) and header in aliases}
    return tuple(mapping.get(header, header) if isinstance(header, str) else header for header in headers), mapping


STUDENT_COLUMNS = {"学生编号": "学号", "学生姓名": "姓名", "学院": "所属学院", "专业名称": "专业"}
