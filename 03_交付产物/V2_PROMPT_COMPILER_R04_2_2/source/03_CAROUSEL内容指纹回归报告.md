# 内容指纹有界回归

原213项字节不变，新增35项仅围绕原碰撞、符号/单位/字段绑定、格式、metadata与现有轮播回归。普通/-O当前各248/248，零失败零跳过。

| 专项 | 普通 | -O |
| --- | --- | --- |
| test_A01_original_exposure_requests (test_sign_normalization.SignNormalizationTests.test_A01_original_exposure_requests) | ok | ok |
| test_A02_original_camera_requests (test_sign_normalization.SignNormalizationTests.test_A02_original_camera_requests) | ok | ok |
| test_B01_signed_one_ev (test_sign_normalization.SignNormalizationTests.test_B01_signed_one_ev) | ok | ok |
| test_B02_signed_two_ev (test_sign_normalization.SignNormalizationTests.test_B02_signed_two_ev) | ok | ok |
| test_B03_signed_45_degrees (test_sign_normalization.SignNormalizationTests.test_B03_signed_45_degrees) | ok | ok |
| test_B04_signed_30_degrees (test_sign_normalization.SignNormalizationTests.test_B04_signed_30_degrees) | ok | ok |
| test_B05_other_existing_light_direction (test_sign_normalization.SignNormalizationTests.test_B05_other_existing_light_direction) | ok | ok |
| test_B06_signed_decimal (test_sign_normalization.SignNormalizationTests.test_B06_signed_decimal) | ok | ok |
| test_B07_magnitude_decimal_not_deleted (test_sign_normalization.SignNormalizationTests.test_B07_magnitude_decimal_not_deleted) | ok | ok |
| test_B08_explicit_plus_not_dropped (test_sign_normalization.SignNormalizationTests.test_B08_explicit_plus_not_dropped) | ok | ok |
| test_C01_json_order (test_sign_normalization.SignNormalizationTests.test_C01_json_order) | ok | ok |
| test_C02_whitespace (test_sign_normalization.SignNormalizationTests.test_C02_whitespace) | ok | ok |
| test_C03_newlines (test_sign_normalization.SignNormalizationTests.test_C03_newlines) | ok | ok |
| test_C04_metadata_count (test_sign_normalization.SignNormalizationTests.test_C04_metadata_count) | ok | ok |
| test_C05_source_refs (test_sign_normalization.SignNormalizationTests.test_C05_source_refs) | ok | ok |
| test_C06_task_id (test_sign_normalization.SignNormalizationTests.test_C06_task_id) | ok | ok |
| test_C07_image_slot_id (test_sign_normalization.SignNormalizationTests.test_C07_image_slot_id) | ok | ok |
| test_C08_unrendered_random_record (test_sign_normalization.SignNormalizationTests.test_C08_unrendered_random_record) | ok | ok |
| test_C09_unicode_minus_format (test_sign_normalization.SignNormalizationTests.test_C09_unicode_minus_format) | ok | ok |
| test_D01_same_field_opposite_sign (test_sign_normalization.SignNormalizationTests.test_D01_same_field_opposite_sign) | ok | ok |
| test_D02_field_names_are_bound (test_sign_normalization.SignNormalizationTests.test_D02_field_names_are_bound) | ok | ok |
| test_D03_units_not_merged (test_sign_normalization.SignNormalizationTests.test_D03_units_not_merged) | ok | ok |
| test_D04_symbol_units_not_deleted (test_sign_normalization.SignNormalizationTests.test_D04_symbol_units_not_deleted) | ok | ok |
| test_D05_same_number_other_visual_parameter (test_sign_normalization.SignNormalizationTests.test_D05_same_number_other_visual_parameter) | ok | ok |
| test_E01_duplicate_content_still_rejected (test_sign_normalization.SignNormalizationTests.test_E01_duplicate_content_still_rejected) | ok | ok |
| test_E02_add_binding_metadata (test_sign_normalization.SignNormalizationTests.test_E02_add_binding_metadata) | ok | ok |
| test_E03_selling_points (test_sign_normalization.SignNormalizationTests.test_E03_selling_points) | ok | ok |
| test_E04_compositions (test_sign_normalization.SignNormalizationTests.test_E04_compositions) | ok | ok |
| test_E05_focus (test_sign_normalization.SignNormalizationTests.test_E05_focus) | ok | ok |
| test_E06_action (test_sign_normalization.SignNormalizationTests.test_E06_action) | ok | ok |
| test_E07_scene (test_sign_normalization.SignNormalizationTests.test_E07_scene) | ok | ok |
| test_E08_sign_direction_changes_fp (test_sign_normalization.SignNormalizationTests.test_E08_sign_direction_changes_fp) | ok | ok |
| test_E09_four_different_images (test_sign_normalization.SignNormalizationTests.test_E09_four_different_images) | ok | ok |
| test_E10_metadata_order (test_sign_normalization.SignNormalizationTests.test_E10_metadata_order) | ok | ok |
| test_E11_stable_digest (test_sign_normalization.SignNormalizationTests.test_E11_stable_digest) | ok | ok |

身份/记录/随机/source_refs/绑定增删重排仍不制造独立；公共商品事实/风格共享时，不同卖点/构图/重点/动作/场景和四图继续通过。两份原metadata攻击输入另原样重放通过。metadata筛选函数的AST和原Profile/配置字节不改，详见scope_proof.json。

数值方向得到不同FP；批量仍按原确定/近似规则判断，数值差异不等于承诺真实图像像素或质量差异。单图/批量职责、QA/审批不变。
