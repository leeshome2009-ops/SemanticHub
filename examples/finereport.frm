<?xml version="1.0" encoding="UTF-8"?>
<Form>
  <TableDataMap>
    <TableData name="payments"><Query><![CDATA[SELECT channel, pay_amount AS amount FROM dwd.payment]]></Query>
      <Parameters><Parameter name="month" type="date"/></Parameters>
    </TableData>
    <TableData name="archived"><Query>SELECT channel FROM dwd.previous</Query></TableData>
  </TableDataMap>
  <Parameters><Parameter name="month" type="date"/></Parameters>
  <ParaContainer><Widget class="demo.DateEditor" id="period" name="month" range="true"/></ParaContainer>
  <Layout class="demo.WCardMainBorderLayout">
    <Widget class="demo.WCardTitleLayout"><InnerWidget class="demo.WCardTagLayout">
      <CardSwitchButton text="渠道明细"/><CardSwitchButton text="均值分析"/>
    </InnerWidget></Widget>
    <Widget class="demo.WCardLayout" showIndex="0">
      <Widget class="demo.WTabFitLayout">
        <WTitleLayout>
          <TitleBoundsWidget><Widget class="demo.Label"><WidgetValue><Value>支付概览</Value></WidgetValue></Widget></TitleBoundsWidget>
          <BodyBoundsWidget><InnerWidget class="demo.ElementCaseEditor" id="sales">
            <FormElementCase><CellElementList>
              <C c="0" r="0"><O t="S">渠道</O></C>
              <C c="1" r="0"><O t="S">支付总金额</O></C>
              <C c="0" r="1"><O t="DSColumn"><Attributes dsName="payments" columnName="channel"/><RG class="demo.CustomGrouper"/></O></C>
              <C c="1" r="1"><O t="DSColumn"><Attributes dsName="payments" columnName="amount"/><RG class="demo.SummaryGrouper"><FN>demo.SumFunction</FN></RG></O></C>
              <C c="2" r="1"><O t="DSColumn"><Attributes dsName="payments" columnName="amount"/><RG class="demo.MonoGrouper"/></O></C>
            </CellElementList></FormElementCase>
          </InnerWidget></BodyBoundsWidget>
        </WTitleLayout>
        <ChartEditor id="overview"><ChartCollection><ReportDataDefinition blockId="sales"><Value>=B2</Value></ReportDataDefinition></ChartCollection></ChartEditor>
      </Widget>
      <Widget class="demo.WTabFitLayout">
        <WTitleLayout><Label text="支付概览"/><body><ChartEditor id="trend"><ChartCollection>
          <MoreNameCDDefinition>
            <TableData class="demo.NameTableData"><Name>payments</Name></TableData>
            <CategoryName value="channel"/>
            <ChartSummaryColumn name="amount" customName="平均支付金额" function="demo.AverageFunction"/>
          </MoreNameCDDefinition>
        </ChartCollection></ChartEditor></body></WTitleLayout>
      </Widget>
    </Widget>
  </Layout>
</Form>
