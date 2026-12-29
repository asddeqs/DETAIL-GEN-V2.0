# 八槽定义映射

Schema原14141字节，SHA10a53ff5c4bd59983173681f370b3f138c27ad9e20a56e235e87bfba80b93e5e；Registry身份/SHA与SPECIFIED_NOT_ACTIVE不变。资源副本仅为完整版本的原字节运行镜像，权威来源仍见AUTHORITY_ORIGINS.json。

| slot_id | slot_name | 版本 | 原始必填 | 原始可选 | R04默认消费 |
| --- | --- | --- | --- | --- | --- |
| SLOT-STYLE_CONFIRMATION | STYLE_CONFIRMATION | 1.0 | style_name, style_keywords, style_source, style_version, confirmation_status | style_reference_asset_ids | 是 |
| SLOT-VISUAL_PARAMETER | VISUAL_PARAMETER | 1.0 | lighting_system, light_direction, light_intensity, shadow_character, color_system, primary_colors, secondary_colors, exposure, contrast, camera_angle, lens_language, depth_of_field, composition, material_rendering, environment_mood | visual_asset_ids, parameter_approval | 是 |
| SLOT-PRODUCT_CONSTRAINT | PRODUCT_CONSTRAINT | 1.0 | appearance, structure, color, proportion, logo_position, key_structures, product_evidence_asset_ids, immutable_attributes | sku_specific_constraints | 是 |
| SLOT-CHARACTER_ACTION_CONSTRAINT | CHARACTER_ACTION_CONSTRAINT | 1.0 | audience, pose, limb_action, hand_structure, wearing_method, person_product_relation, anatomy_limits | action_reference_asset_ids, not_applicable_reason | 是 |
| SLOT-COPY_LAYOUT_CONSTRAINT | COPY_LAYOUT_CONSTRAINT | 1.0 | copy_content, headline, subheadline, font, font_size, color, position, alignment, line_spacing, layer_requirements | layout_asset_ids, post_composite_mode | 是 |
| SLOT-IMAGE_GENERATION | IMAGE_GENERATION | 1.0 | task_id, product_id, image_slot_id, prompt_profile_id, slot_interface_version, input_snapshot_ref, source_asset_ids | sku_ids, badcase_ref | 是 |
| SLOT-TEXT_LAYER_GENERATION | TEXT_LAYER_GENERATION | 1.0 | approved_base_image_ref, copy_layout_constraint_ref, confirmed_copy_ref, font_layout_config_ref | badcase_ref | 保留记录；默认未消费 |
| SLOT-FINAL_IMAGE_OUTPUT | FINAL_IMAGE_OUTPUT | 1.0 | image_id, task_id, product_id, image_slot_id, prompt_profile_id, prompt_version, source_asset_ids, source_hashes, output_path, output_sha256, generation_status, review_status | sku_ids, compiled_input_snapshot_ref, text_layer_ref, badcase_ref | 保留记录；默认未消费 |

原必填规则对每一个已提供exchange/payload完整执行；未提供exchange不被标为原Schema通过。八个槽位身份始终必须保留。模板compile_slots/required_slots决定本次编译消费哪些已提供的数据，不改原槽的必填规则，不把第七/八槽改成OPTIONAL。第七/八槽没有输入时使用wrapper exchange=null、input_sha256=null、source_refs=[]、variables={}并记录NOT_PROVIDED；编译器不生成后续图片结果。

exchange、finalOutput字段结构/原始类型从Schema动态读取；通用slot_payload的各业务字段类型原Schema未全部细化，复用R01的版本化Profile.field_types作为附加输入合同，不能把该附加合同宣称为原Schema字段定义。finalOutput通过原必填字段集合对应子合同，验证其原SHA正则等规则。业务Python没有八槽字段/编号的第二份定义表。
