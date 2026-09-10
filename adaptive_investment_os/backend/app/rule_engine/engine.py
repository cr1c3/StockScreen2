import os
import yaml
from sqlalchemy import select, and_, or_, text
from sqlalchemy.orm import Session
from app.models.feature import FeatureStore
from app.models.stock import StockMetadata

class RuleEngine:
    def __init__(self, rules_dir: str = None):
        if rules_dir is None:
            # engine.py 파일과 같은 위치의 rules 폴더 경로 기본값 설정
            rules_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules")
        self.rules_dir = rules_dir
        self._cache = {}

    def load_rule(self, rule_name: str) -> dict:
        """
        YAML 형식의 룰 파일을 로드합니다.
        """
        # 규칙 이름 뒤에 .yaml이 안 붙어있을 경우 붙여줌
        if not rule_name.endswith(".yaml") and not rule_name.endswith(".yml"):
            rule_file = f"{rule_name}.yaml"
        else:
            rule_file = rule_name
            
        rule_path = os.path.join(self.rules_dir, rule_file)
        
        try:
            with open(rule_path, "r", encoding="utf-8") as f:
                rule_data = yaml.safe_load(f)
            return rule_data
        except Exception as e:
            print(f"❌ [Rule Engine] 룰 파일 로드 실패 ({rule_path}): {e}")
            raise FileNotFoundError(f"Rule file not found at {rule_path}")

    def build_query(self, rule_name: str, base_date):
        """
        YAML 규칙 제약조건에 맞춰 SQLAlchemy Select Statement를 동적 생성합니다. (스팩 종목 자동 클린징 필터링 적용)
        """
        rule = self.load_rule(rule_name)
        constraints = rule.get("constraints", [])
        
        # 스팩(SPAC) 종목 제외를 위한 서브쿼리
        spac_subquery = select(StockMetadata.ticker).where(
            or_(StockMetadata.company_name.like('%스팩%'), StockMetadata.company_name.like('%SPAC%'))
        )

        # 기본 SELECT 쿼리 설정 (스팩 종목 클린징 포함)
        stmt = select(FeatureStore).where(
            and_(
                FeatureStore.base_date == base_date,
                FeatureStore.ticker.not_in(spac_subquery)
            )
        )
        conditions = []
        
        for c in constraints:
            column_name = c.get("column")
            operator = c.get("operator")
            value_type = c.get("value_type", "constant")
            value = c.get("value")
            
            # FeatureStore 모델의 속성 추출
            if not hasattr(FeatureStore, column_name):
                print(f"⚠️ [Rule Engine] FeatureStore 모델에 '{column_name}' 컬럼이 없습니다. 건너뜁니다.")
                continue
                
            col_attr = getattr(FeatureStore, column_name)
            
            # 비교 대상 값 정의 (컬럼 대 컬럼 또는 컬럼 대 상수)
            if value_type == "column":
                if not hasattr(FeatureStore, value):
                    print(f"⚠️ [Rule Engine] 비교 대상 컬럼 '{value}'이 FeatureStore 모델에 없습니다. 건너뜁니다.")
                    continue
                compare_val = getattr(FeatureStore, value)
            else:
                compare_val = value
                
            # 연산자 매핑
            if operator == "eq":
                conditions.append(col_attr == compare_val)
            elif operator == "neq":
                conditions.append(col_attr != compare_val)
            elif operator == "gt":
                conditions.append(col_attr > compare_val)
            elif operator == "gte":
                conditions.append(col_attr >= compare_val)
            elif operator == "lt":
                conditions.append(col_attr < compare_val)
            elif operator == "lte":
                conditions.append(col_attr <= compare_val)
            elif operator == "in":
                if isinstance(compare_val, list):
                    conditions.append(col_attr.in_(compare_val))
                else:
                    conditions.append(col_attr == compare_val)
                    
        if conditions:
            stmt = stmt.where(and_(*conditions))
            
        return stmt

    def execute_rule(self, session: Session, rule_name: str, base_date) -> list:
        """
        지정된 날짜에 대해 룰에 필터링되는 후보 종목군 리스트를 조회합니다.
        """
        cache_key = (rule_name, str(base_date))
        if cache_key in self._cache:
            return self._cache[cache_key]
            
        stmt = self.build_query(rule_name, base_date)
        
        try:
            results = session.execute(stmt).scalars().all()
            print(f"🎯 [Rule Engine] '{rule_name}' 규칙 실행 완료. {len(results)}개 후보 종목 발굴.")
            self._cache[cache_key] = results
            return results
        except Exception as e:
            print(f"❌ [Rule Engine] 규칙 실행 에러: {e}")
            return []
